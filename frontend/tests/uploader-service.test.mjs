import assert from 'node:assert/strict';
import { setImmediate as nextTurn } from 'node:timers/promises';
import { test } from 'node:test';
import { PiniaColada } from '@pinia/colada';
import { createPinia, disposePinia, setActivePinia } from 'pinia';
import { createApp, effectScope } from 'vue';
import { deferred, importTypeScript } from './helpers/typescript.mjs';

const ownerId = 'owner';

async function fixture(t) {
    const queuedUploads = new Map();
    const storedFiles = new Map();
    const files = {
        save: t.mock.fn(async (owner, id, file) => {
            assert.equal(owner, ownerId);
            storedFiles.set(id, file);
        }),
        get: t.mock.fn(async (owner, id) => {
            assert.equal(owner, ownerId);
            return storedFiles.get(id) ?? null;
        }),
        remove: t.mock.fn(async (owner, id) => {
            assert.equal(owner, ownerId);
            storedFiles.delete(id);
        }),
    };
    const database = {
        execute: t.mock.fn(async (sql, [id, file_id, filename, size_bytes, created_at]) => {
            if (sql.startsWith('INSERT INTO scheduled_uploads')) {
                queuedUploads.set(id, { id, file_id, filename, size_bytes, created_at });
            } else {
                assert.equal(sql, 'DELETE FROM scheduled_uploads WHERE id = ?');
                queuedUploads.delete(id);
            }
        }),
        getAll: t.mock.fn(async () => [...queuedUploads.values()]),
        getOptional: t.mock.fn(async (_sql, [id]) => queuedUploads.get(id) ?? null),
    };
    const uploadVideoTus = t.mock.fn(async () => {});
    const { UploaderService } = await importTypeScript(t, 'src/lib/uploaderService.ts', {
        'src/lib/auth': { getAuthSubject: () => ownerId },
        'src/lib/utils/taskTusUpload': { uploadVideoTus },
    });

    const locks = new Map();
    const requestLock = t.mock.fn((name, { signal }, callback) => {
        const previous = locks.get(name) ?? Promise.resolve();
        const current = previous.then(() => {
            signal.throwIfAborted();
            return callback();
        });
        locks.set(
            name,
            current.catch(() => {}),
        );
        return current;
    });
    const navigatorDescriptor = Object.getOwnPropertyDescriptor(globalThis, 'navigator');
    Object.defineProperty(globalThis, 'navigator', {
        configurable: true,
        value: { locks: { request: requestLock } },
    });
    t.after(() => {
        if (navigatorDescriptor) {
            Object.defineProperty(globalThis, 'navigator', navigatorDescriptor);
        } else {
            delete globalThis.navigator;
        }
    });

    const service = new UploaderService(database, ownerId, files);
    return { service, database, files, storedFiles, uploadVideoTus, requestLock };
}

async function attachManager(t, service, online = true) {
    const browserWindow = new EventTarget();
    const windowDescriptor = Object.getOwnPropertyDescriptor(globalThis, 'window');
    Object.defineProperty(globalThis, 'window', { configurable: true, value: browserWindow });
    globalThis.navigator.onLine = online;

    const { useOnlineConnection } = await importTypeScript(
        t,
        'src/composables/useOnlineConnection.ts',
        {
            vue: import.meta.resolve('vue'),
        },
    );
    const { useUploadManager } = await importTypeScript(t, 'src/stores/uploadManager.ts', {
        pinia: import.meta.resolve('pinia'),
        vue: import.meta.resolve('vue'),
        'src/composables/useOnlineConnection': { useOnlineConnection },
    });
    const { useScheduleUploadMutation } = await importTypeScript(
        t,
        'src/mutations/scheduledUploads.ts',
        {
            '@pinia/colada': import.meta.resolve('@pinia/colada'),
            'src/stores/uploadManager': { useUploadManager },
        },
    );

    const app = createApp({});
    const pinia = createPinia();
    const scope = effectScope();
    app.use(pinia);
    app.use(PiniaColada, { mutationOptions: { gcTime: Infinity } });
    const mutation = app.runWithContext(() => scope.run(useScheduleUploadMutation));
    const manager = useUploadManager(pinia);
    const detach = manager.attach(service);

    t.after(() => {
        scope.stop();
        disposePinia(pinia);
        setActivePinia(undefined);
        if (windowDescriptor) Object.defineProperty(globalThis, 'window', windowDescriptor);
        else delete globalThis.window;
    });

    return {
        manager,
        mutation,
        detach,
        setOnline(value) {
            globalThis.navigator.onLine = value;
            browserWindow.dispatchEvent(new Event(value ? 'online' : 'offline'));
        },
    };
}

function video() {
    return new File(['video'], 'clip.mp4', { type: 'video/mp4' });
}

test('add stores the file before inserting the row and returns its metadata', async (t) => {
    const { service, database, storedFiles } = await fixture(t);
    const file = video();
    database.execute.mock.mockImplementation(async (_sql, [id, fileId]) => {
        assert.equal(id, fileId);
        assert.equal(storedFiles.get(fileId), file);
    });

    const row = await service.add(file);

    assert.equal(row.id, row.file_id);
    assert.equal(row.filename, file.name);
    assert.equal(row.size_bytes, file.size);
    assert.equal(new Date(row.created_at).toISOString(), row.created_at);
    const [sql, parameters] = database.execute.mock.calls[0].arguments;
    assert.match(sql, /INSERT INTO scheduled_uploads/);
    assert.deepEqual(parameters, [
        row.id,
        row.file_id,
        row.filename,
        row.size_bytes,
        row.created_at,
    ]);
});

test('add removes the saved file after a failed insertion', async (t) => {
    const { service, database, files, storedFiles } = await fixture(t);
    const failure = new Error('Could not insert row');
    database.execute.mock.mockImplementation(async () => {
        throw failure;
    });

    await assert.rejects(service.add(video()), failure);
    const [, fileId] = files.save.mock.calls[0].arguments;
    assert.deepEqual(files.remove.mock.calls[0].arguments, [ownerId, fileId]);
    assert.equal(storedFiles.size, 0);
});

test('list requests all queued rows oldest first, ordered by ID on ties', async (t) => {
    const { service, database } = await fixture(t);
    const rows = [
        { id: 'a', created_at: '2026-12-01T08:00:00.000Z' },
        { id: 'b', created_at: '2026-12-01T08:00:00.000Z' },
        { id: 'c', created_at: '2026-12-02T08:00:00.000Z' },
    ];
    database.getAll.mock.mockImplementation(async (sql) => {
        assert.match(sql, /FROM scheduled_uploads\s+ORDER BY created_at ASC, id ASC\s*$/);
        return rows;
    });

    assert.deepEqual(await service.list(), rows);
});

test('a failed transfer preserves the file and row for a retry using the same ID', async (t) => {
    const { service, database, storedFiles, uploadVideoTus } = await fixture(t);
    const file = video();
    const row = await service.add(file);
    const { signal } = new AbortController();
    const failure = new Error('Upload interrupted');
    uploadVideoTus.mock.mockImplementationOnce(async () => {
        throw failure;
    });

    await assert.rejects(service.process(row, signal), failure);
    assert.equal(storedFiles.get(row.file_id), file);
    assert.equal(database.execute.mock.callCount(), 1);

    assert.deepEqual(await service.process(row, signal), { status: 'uploaded' });
    assert.deepEqual(
        uploadVideoTus.mock.calls.map((call) => call.arguments),
        Array(2).fill([file, { ownerId, uploadId: row.id, uploadUrl: null, signal }]),
    );
    assert.equal(database.getAll.mock.callCount(), 0);
    assert.deepEqual(database.execute.mock.calls[1].arguments, [
        'DELETE FROM scheduled_uploads WHERE id = ?',
        [row.id],
    ]);
    assert.equal(storedFiles.size, 0);
});

test('cancellation before deletion preserves the file and row', async (t) => {
    const { service, database, storedFiles, uploadVideoTus } = await fixture(t);
    const file = video();
    const row = await service.add(file);
    const controller = new AbortController();
    uploadVideoTus.mock.mockImplementation(async () => controller.abort());

    await assert.rejects(service.process(row, controller.signal), { name: 'AbortError' });
    assert.equal(database.execute.mock.callCount(), 1);
    assert.equal(storedFiles.get(row.file_id), file);
});

test('returns the file cleanup error after a successful transfer and dequeue', async (t) => {
    const { service, database, files, uploadVideoTus } = await fixture(t);
    const row = await service.add(video());
    const failure = new Error('File could not be removed');
    files.remove.mock.mockImplementation(async () => {
        throw failure;
    });

    assert.deepEqual(await service.process(row, new AbortController().signal), {
        status: 'uploaded_with_cleanup_error',
        error: failure,
    });
    assert.equal(uploadVideoTus.mock.callCount(), 1);
    assert.deepEqual(database.execute.mock.calls[1].arguments, [
        'DELETE FROM scheduled_uploads WHERE id = ?',
        [row.id],
    ]);
});

test('concurrent calls for the same row share a lock and only transfer once', async (t) => {
    const { service, uploadVideoTus, requestLock } = await fixture(t);
    const row = await service.add(video());
    const transfer = deferred();
    uploadVideoTus.mock.mockImplementation(() => transfer.promise);

    const first = service.process(row, new AbortController().signal);
    const second = service.process(row, new AbortController().signal);

    await nextTurn();
    assert.equal(uploadVideoTus.mock.callCount(), 1);
    assert.deepEqual(
        requestLock.mock.calls.map((call) => call.arguments[0]),
        [`hud-scheduled-upload:${ownerId}:${row.id}`, `hud-scheduled-upload:${ownerId}:${row.id}`],
    );

    transfer.resolve();
    assert.deepEqual(await first, { status: 'uploaded' });
    assert.deepEqual(await second, { status: 'already_processed' });
    assert.equal(uploadVideoTus.mock.callCount(), 1);
});

test('a queued row with a missing file still fails', async (t) => {
    const { service, storedFiles, uploadVideoTus } = await fixture(t);
    const row = await service.add(video());
    storedFiles.delete(row.file_id);

    await assert.rejects(service.process(row, new AbortController().signal), /file is missing/);
    assert.equal(uploadVideoTus.mock.callCount(), 0);
    assert.deepEqual(await service.list(), [row]);
});

test('the mutation queues offline and reconnect processes the saved upload', async (t) => {
    const { service, database, uploadVideoTus } = await fixture(t);
    const { mutation, setOnline } = await attachManager(t, service, false);

    const id = await mutation.mutateAsync(video());
    assert.equal(database.getAll.mock.callCount(), 0);
    assert.equal(uploadVideoTus.mock.callCount(), 0);

    setOnline(true);
    await nextTurn();
    assert.equal(uploadVideoTus.mock.callCount(), 1);
    assert.equal(uploadVideoTus.mock.calls[0].arguments[1].uploadId, id);
    assert.deepEqual(await service.list(), []);
});

test('scheduling and reconnect transfer a shared row once while other files can start', async (t) => {
    const { service, uploadVideoTus, requestLock } = await fixture(t);
    const transfer = deferred();
    uploadVideoTus.mock.mockImplementationOnce(() => transfer.promise);
    const warning = t.mock.method(console, 'warn', () => {});
    const { mutation, setOnline } = await attachManager(t, service);

    const firstId = await mutation.mutateAsync(video());
    assert.equal(mutation.isLoading.value, false);
    setOnline(false);
    setOnline(true);
    await nextTurn();
    assert.equal(requestLock.mock.callCount(), 2);
    assert.equal(uploadVideoTus.mock.callCount(), 1);

    const secondId = await mutation.mutateAsync(video());
    await nextTurn();
    assert.deepEqual(
        uploadVideoTus.mock.calls.map(({ arguments: [, options] }) => options.uploadId),
        [firstId, secondId],
    );

    transfer.resolve();
    await nextTurn();
    assert.equal(uploadVideoTus.mock.callCount(), 2);
    assert.equal(warning.mock.callCount(), 0);
    assert.deepEqual(await service.list(), []);
});

test('pause waits for a transfer to stop and resume drains the saved row', async (t) => {
    const { service, uploadVideoTus } = await fixture(t);
    const row = await service.add(video());
    const transfer = deferred();
    uploadVideoTus.mock.mockImplementationOnce(async (_file, { signal }) => {
        await transfer.promise;
        signal.throwIfAborted();
    });

    const { manager, setOnline } = await attachManager(t, service);
    await nextTurn();

    assert.equal(uploadVideoTus.mock.callCount(), 1);
    const { signal } = uploadVideoTus.mock.calls[0].arguments[1];

    let stopped = false;
    const pause = manager.pause().then(() => {
        stopped = true;
    });

    assert.equal(signal.aborted, true);
    setOnline(false);
    setOnline(true);
    await assert.rejects(manager.scheduleUpload(video()), /uploads are paused/i);
    await nextTurn();
    assert.equal(stopped, false);
    assert.equal(uploadVideoTus.mock.callCount(), 1);

    transfer.resolve();
    await pause;
    assert.deepEqual(await service.list(), [row]);

    manager.resume();
    await nextTurn();
    assert.equal(uploadVideoTus.mock.callCount(), 2);
    assert.equal(uploadVideoTus.mock.calls[1].arguments[1].uploadId, row.id);
    assert.deepEqual(await service.list(), []);
});

test('an online startup continues after a failure and detaching aborts the active transfer', async (t) => {
    const { service, uploadVideoTus } = await fixture(t);
    const rows = [
        await service.add(video()),
        await service.add(video()),
        await service.add(video()),
    ];
    const failure = new Error('Transfer failed');
    const warning = t.mock.method(console, 'warn', () => {});
    uploadVideoTus.mock.mockImplementationOnce(async () => {
        throw failure;
    });
    uploadVideoTus.mock.mockImplementationOnce(
        (_file, { signal }) =>
            new Promise((_resolve, reject) => {
                signal.addEventListener('abort', () => reject(signal.reason), { once: true });
            }),
        1,
    );

    const { detach, mutation } = await attachManager(t, service);
    await nextTurn();
    assert.equal(uploadVideoTus.mock.callCount(), 2);
    const { signal, uploadId } = uploadVideoTus.mock.calls[1].arguments[1];
    assert.equal(uploadId, rows[1].id);
    assert.equal(signal.aborted, false);

    detach();
    assert.equal(signal.aborted, true);
    await nextTurn();
    assert.equal(uploadVideoTus.mock.callCount(), 2);
    assert.deepEqual(
        warning.mock.calls.map((call) => call.arguments),
        [['Could not process upload', rows[0].id, failure]],
    );
    assert.deepEqual(await service.list(), rows);
    await assert.rejects(mutation.mutateAsync(video()), /upload session is unavailable/);
});
