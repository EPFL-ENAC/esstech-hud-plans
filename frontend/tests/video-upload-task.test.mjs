import assert from 'node:assert/strict';
import { setImmediate as nextTurn } from 'node:timers/promises';
import { test } from 'node:test';
import { deferred, importTypeScript } from './helpers/typescript.mjs';
import { MemoryLocalUploadsRegistry } from './helpers/localUploadsRegistry.mjs';

const tusEndpoint = 'https://hud.test/tus/files/';
const uploadId = 'aabbccdd-0011-4233-8444-556677889900';
const uploadPath = `/tus/files/${uploadId.replaceAll('-', '')}`;

class ApiError extends Error {
    constructor(message, status, body) {
        super(message);
        this.status = status;
        this.body = body;
    }
}

class DetailedError extends Error {
    constructor(message, status, method) {
        super(message);
        this.originalResponse = status === 0 ? null : { getStatus: () => status };
        this.originalRequest = method ? { getMethod: () => method } : null;
    }
}

const api = {
    ApiError,
    requestJson() {
        assert.fail('Uploads must not use requestJson');
    },
};

async function loadTransport(t, tus, auth) {
    const boot = { tusEndpoint };
    return importTypeScript(t, 'src/lib/utils/taskTusUpload.ts', {
        'tus-js-client': tus,
        'src/boot/api': boot,
        'src/lib/api': api,
        'src/lib/auth': auth,
        './tusUploadId': await importTypeScript(t, 'src/lib/utils/tusUploadId.ts', {
            'src/boot/api': boot,
        }),
    });
}

async function fixture(t, { abortPromise = Promise.resolve() } = {}) {
    const uploads = [];
    const announced = new Set();
    let ownerId = 'owner';
    let token = 'first-token';

    const auth = {
        getAuthSubject: () => ownerId,
        getAccessToken: () => token,
    };

    class Upload {
        constructor(file, options) {
            this.file = file;
            this.options = options;
            this.url = options.uploadUrl;
            this.aborts = [];
            uploads.push(this);
        }

        start() {}

        findPreviousUploads() {
            assert.fail('Task uploads must not discover previous uploads');
        }

        abort(terminate) {
            this.aborts.push(terminate);
            return abortPromise;
        }
    }

    const transport = await loadTransport(t, { Upload, DetailedError }, auth);
    const tasks = await importTypeScript(t, 'src/lib/networkDependentTasks.ts', {
        vue: import.meta.resolve('vue'),
    });
    const idempotency = await importTypeScript(t, 'src/lib/idempotentRequests.ts', {
        'src/lib/api': api,
    });
    const localUploads = await importTypeScript(t, 'src/lib/localUploadsRegistry.ts', {
        'src/lib/api': api,
    });
    const registry = new MemoryLocalUploadsRegistry();
    const localUpload = await registry.create(
        'owner',
        new File(['video'], 'clip.mp4', { type: 'video/mp4' }),
    );
    const uploadUrl = `${tusEndpoint}${localUpload.id.replaceAll('-', '')}`;
    const { VideoUploadTask } = await importTypeScript(t, 'src/lib/videoUploadTask.ts', {
        vue: import.meta.resolve('vue'),
        'src/lib/api': api,
        'src/lib/idempotentRequests': idempotency,
        'src/lib/networkDependentTasks': tasks,
        'src/lib/utils/taskTusUpload': transport,
        'src/lib/localUploadsRegistry': localUploads,
    });

    return {
        uploads,
        registry,
        localUpload,
        uploadUrl,
        LocalUploadStorageError: localUploads.LocalUploadStorageError,
        restore: (snapshot) => VideoUploadTask.deserialize(snapshot, registry),
        task: (options = {}) =>
            new VideoUploadTask({
                ownerId: 'owner',
                label: 'Upload video',
                localUploadId: localUpload.id,
                uploads: registry,
                ...options,
            }),
        async announce(index, url = uploadUrl) {
            const upload = uploads[index];
            const stored = await registry.get('owner', localUpload.id);
            if (!announced.has(index)) {
                try {
                    await upload.options.onAfterResponse(
                        {
                            getMethod: () => (stored.remote === null ? 'POST' : 'HEAD'),
                            getURL: () => (stored.remote === null ? tusEndpoint : url),
                        },
                        tusResponse(stored.remote === null ? 201 : 200, { Location: url }),
                    );
                } catch {
                    return;
                }
                announced.add(index);
            }
            if (upload.aborts.length > 0) return;
            upload.url = url;
            upload.options.onUploadUrlAvailable();
        },
        setOwner(value) {
            ownerId = value;
        },
        setToken(value) {
            token = value;
        },
    };
}

test('missing local uploads fail before transport creation', async (t) => {
    const f = await fixture(t);
    const task = f.task({ localUploadId: 'missing' });
    await task.retryOrResume();
    assert.equal(task.state.status, 'failed');
    assert.match(task.failure.message, /Local upload is missing/);
    assert.equal(f.uploads.length, 0);
});

test('publishes progress, early availability, and completion', async (t) => {
    const f = await fixture(t);
    const available = [];
    const completed = [];
    const task = f.task({
        onUploadAvailable: (id) => available.push(id),
        onCompleted: (result) => completed.push(result),
    });

    const attempt = task.retryOrResume();
    await nextTurn();

    await f.announce(0);
    await f.announce(0);
    f.uploads[0].options.onProgress(2, 5);

    assert.deepEqual(available, [f.localUpload.id]);
    assert.deepEqual((await f.registry.get('owner', task.localUploadId)).remote, {
        uploadId: f.localUpload.id,
        uploadUrl: f.uploadUrl,
    });
    assert.equal(task.state.status, 'running');
    assert.deepEqual(task.state.progress, {
        completed: 2,
        total: 5,
    });

    f.uploads[0].options.onSuccess();

    const result = await attempt;
    assert.deepEqual(result, {
        uploadId: f.localUpload.id,
        resumed: false,
    });
    assert.deepEqual(completed, [result]);
    assert.equal(task.state.status, 'completed');
});

test('retry uses the exact URL without discovery or replacement', async (t) => {
    const f = await fixture(t);
    const available = [];
    const task = f.task({
        onUploadAvailable: (id) => available.push(id),
    });

    const firstAttempt = task.retryOrResume();
    await nextTurn();

    assert.equal(f.uploads[0].options.uploadUrl, f.uploadUrl);
    assert.equal(f.uploads[0].options.storeFingerprintForResuming, false);
    assert.equal(f.uploads[0].options.removeFingerprintOnSuccess, false);

    await f.announce(0);
    assert.equal(f.uploads[0].options.endpoint, null);

    await task.pause();
    await firstAttempt;

    const secondAttempt = task.retryOrResume();
    await nextTurn();

    const upload = f.uploads[1];
    assert.equal(upload.options.uploadUrl, f.uploadUrl);
    assert.equal(upload.options.endpoint, null);
    assert.deepEqual(upload.options.retryDelays, [0, 1000, 3000, 5000, 10000, 20000]);

    await f.announce(1);
    upload.options.onSuccess();

    assert.deepEqual(await secondAttempt, {
        uploadId: f.localUpload.id,
        resumed: true,
    });
    assert.deepEqual(available, [f.localUpload.id]);
});

test('a restored task probes its persisted ID even without a remote checkpoint', async (t) => {
    const f = await fixture(t);
    const task = f.task();
    const attempt = task.retryOrResume();
    await nextTurn();
    await task.pause();
    await attempt;
    assert.equal((await f.registry.get('owner', task.localUploadId)).remote, null);

    const restored = f.restore(task.serialize());
    const retry = restored.retryOrResume();
    await nextTurn();
    const upload = f.uploads[1];
    assert.equal(upload.options.uploadUrl, f.uploadUrl);
    await upload.options.onAfterResponse(
        { getMethod: () => 'HEAD', getURL: () => f.uploadUrl },
        tusResponse(200, { 'Upload-Offset': '2', 'Upload-Length': '5' }),
    );
    upload.options.onUploadUrlAvailable();
    upload.options.onSuccess();

    assert.deepEqual(await retry, { uploadId: f.localUpload.id, resumed: true });
    assert.deepEqual((await f.registry.get('owner', restored.localUploadId)).remote, {
        uploadId: f.localUpload.id,
        uploadUrl: f.uploadUrl,
    });
});

test('reads the token for each request and detects account changes', async (t) => {
    const f = await fixture(t);
    const task = f.task();
    const attempt = task.retryOrResume();
    await nextTurn();

    const headers = [];
    const request = {
        getMethod: () => 'PATCH',
        setHeader: (...args) => headers.push(args),
    };
    const upload = f.uploads[0];

    upload.options.onBeforeRequest(request);
    f.setToken('refreshed-token');
    upload.options.onBeforeRequest(request);

    assert.deepEqual(headers, [
        ['Authorization', 'Bearer first-token'],
        ['Authorization', 'Bearer refreshed-token'],
    ]);

    f.setOwner('another-owner');
    assert.throws(() => upload.options.onBeforeRequest(request), { name: 'AbortError' });
    await attempt;

    assert.equal(task.state.status, 'blocked');
    assert.equal(task.failure.status, 401);
    assert.deepEqual(upload.aborts, [false]);
});

test('cancellation waits for cleanup and suppresses late callbacks', async (t) => {
    const cleanup = deferred();
    const f = await fixture(t, {
        abortPromise: cleanup.promise,
    });
    const completed = [];
    const task = f.task({
        onCompleted: (result) => completed.push(result),
    });

    const attempt = task.retryOrResume();
    await nextTurn();

    await f.announce(0);
    f.uploads[0].options.onProgress(2, 5);

    const cancellation = task.cancel();

    f.uploads[0].options.onProgress(5, 5);
    f.uploads[0].options.onSuccess();
    await nextTurn();

    assert.equal(task.state.status, 'cancelling');
    assert.deepEqual(task.state.progress, {
        completed: 2,
        total: 5,
    });
    assert.deepEqual(completed, []);

    cleanup.resolve();
    await cancellation;
    await attempt;

    assert.equal(task.state.status, 'cancelled');
    assert.deepEqual(f.uploads[0].aborts, [false]);
    assert.deepEqual(completed, []);
});

for (const [status, expected] of [
    [0, 'waiting'],
    [408, 'waiting'],
    [409, 'waiting'],
    [423, 'waiting'],
    [429, 'waiting'],
    [503, 'waiting'],
    [401, 'blocked'],
    [403, 'blocked'],
    [400, 'failed'],
    [404, 'failed'],
    [410, 'failed'],
]) {
    test(`HTTP ${status} produces ${expected}`, async (t) => {
        const f = await fixture(t);
        const task = f.task();
        const attempt = task.retryOrResume();
        await nextTurn();

        f.uploads[0].options.onError(new DetailedError('Upload failed', status));
        await attempt;

        assert.equal(task.state.status, expected);
        assert.equal(task.failure.status, status);
    });
}

for (const [location, message] of [
    [tusEndpoint, 'Upload has no location ID'],
    [new URL(uploadPath, tusEndpoint).href, 'Upload location does not match the requested ID'],
]) {
    test(`${message} produces a permanent failure`, async (t) => {
        const f = await fixture(t);
        const task = f.task();
        const attempt = task.retryOrResume();
        await nextTurn();

        await f.announce(0, location);
        await attempt;

        assert.equal(task.state.status, 'failed');
        assert.equal(task.failure.message, message);
        assert.equal((await f.registry.get('owner', task.localUploadId)).remote, null);
    });
}

test('a creation conflict that outlasts transport retries fails the task', async (t) => {
    const f = await fixture(t);
    const task = f.task();
    const attempt = task.retryOrResume();
    await nextTurn();

    f.uploads[0].options.onError(new DetailedError('Upload failed', 409, 'POST'));
    await attempt;

    assert.equal(task.state.status, 'failed');
    assert.match(task.failure.message, /Start a new upload/);
});

test('availability callback failure does not fail the upload', async (t) => {
    const warn = t.mock.method(console, 'warn', () => {});
    const f = await fixture(t);
    const task = f.task({
        onUploadAvailable: async () => {
            throw new Error('Navigation failed');
        },
    });

    const attempt = task.retryOrResume();
    await nextTurn();

    await f.announce(0);
    await nextTurn();
    f.uploads[0].options.onSuccess();
    await attempt;

    assert.equal(task.state.status, 'completed');
    assert.equal(warn.mock.callCount(), 1);
});

function tusResponse(status, headers = {}) {
    return {
        getStatus: () => status,
        getHeader: (name) => headers[name],
        getBody: () => '',
        getUnderlyingObject: () => null,
    };
}

async function realTransport(t, respond, { direct = false } = {}) {
    const tus = await import('tus-js-client');
    const requests = [];
    const forbiddenStorage = () => {
        assert.fail('Task uploads must not use URL storage');
    };

    class Upload extends tus.Upload {
        constructor(file, options) {
            super(file, {
                ...options,
                ...(!direct && {
                    urlStorage: {
                        findAllUploads: forbiddenStorage,
                        findUploadsByFingerprint: forbiddenStorage,
                        addUpload: forbiddenStorage,
                        removeUpload: forbiddenStorage,
                    },
                }),
                fileReader: {
                    async openFile() {
                        return {
                            size: file.size,
                            async slice(start, end) {
                                return { value: file.slice(start, end), done: end >= file.size };
                            },
                            close() {},
                        };
                    },
                },
                httpStack: {
                    getName: () => 'test',
                    createRequest(method, url) {
                        const request = { method, url, headers: new Map(), body: null };
                        requests.push(request);

                        return {
                            getMethod: () => method,
                            getURL: () => url,
                            getHeader: (name) => request.headers.get(name),
                            getUnderlyingObject: () => null,
                            setHeader(name, value) {
                                request.headers.set(name, value);
                            },
                            setProgressHandler() {},
                            async abort() {},
                            async send(body) {
                                request.body = body;
                                return respond(request);
                            },
                        };
                    },
                },
            });
        }
    }

    const tusModule = { Upload, DetailedError: tus.DetailedError };
    const auth = { getAuthSubject: () => 'owner', getAccessToken: () => 'token' };
    const boot = { tusEndpoint };
    const transport = direct
        ? await importTypeScript(t, 'src/lib/utils/tusUpload.ts', {
              'tus-js-client': tusModule,
              'src/boot/api': boot,
              'src/lib/api': api,
              'src/lib/auth': auth,
              './tusUploadId': await importTypeScript(t, 'src/lib/utils/tusUploadId.ts', {
                  'src/boot/api': boot,
              }),
          })
        : await loadTransport(t, tusModule, auth);
    return { ...transport, requests };
}

for (const direct of [true, false]) {
    const flow = direct ? 'direct' : 'queued';

    test(`real Tus recovers a lost ${flow} POST by resuming the same ID`, async (t) => {
        let submittedId;
        let expectedUrl;
        const checkpoints = [];
        const available = [];
        const transport = await realTransport(
            t,
            async (request) => {
                if (request.method === 'POST') {
                    assert.equal(submittedId, undefined);
                    submittedId = request.headers.get('X-HUD-Upload-ID');
                    assert.match(submittedId, /^[0-9a-f-]{36}$/);
                    expectedUrl = `${tusEndpoint}${submittedId.replaceAll('-', '')}`;
                    throw new Error('Response lost after creation');
                }
                if (request.method === 'HEAD') {
                    if (!submittedId) return tusResponse(404);
                    assert.equal(request.url, expectedUrl);
                    return tusResponse(200, { 'Upload-Offset': '2', 'Upload-Length': '5' });
                }
                assert.equal(request.url, expectedUrl);
                assert.equal(request.headers.get('Upload-Offset'), '2');
                assert.equal(await request.body.text(), 'deo');
                return tusResponse(204, { 'Upload-Offset': '5' });
            },
            { direct },
        );
        const file = new File(['video'], 'clip.mp4');
        const result = direct
            ? await transport.uploadVideoResumable(file, {
                  subject: 'owner',
                  onUploadAvailable: (id) => available.push(id),
              })
            : await transport.uploadVideoTus(file, {
                  ownerId: 'owner',
                  uploadId,
                  uploadUrl: null,
                  signal: new AbortController().signal,
                  onCheckpoint: async (remote) => checkpoints.push(remote),
                  onProgress() {},
                  onUploadAvailable: (value) => available.push(value.uploadId),
              });

        assert.equal(transport.requests[0].url, expectedUrl);
        assert.deepEqual(
            transport.requests.map(({ method }) => method),
            ['HEAD', 'POST', 'HEAD', 'PATCH'],
        );
        assert.deepEqual(available, [submittedId]);
        assert.equal(result.uploadId, submittedId);
        assert.equal(result.resumed, true);
        if (!direct) assert.deepEqual(checkpoints, [{ uploadId, uploadUrl: expectedUrl }]);
    });
}

test('real Tus resumes by ID without lifecycle callbacks', async (t) => {
    const uploadUrl = new URL(uploadPath, tusEndpoint).href;
    const transport = await realTransport(t, async (request) => {
        assert.equal(request.url, uploadUrl);
        if (request.method === 'HEAD') {
            return tusResponse(200, { 'Upload-Offset': '2', 'Upload-Length': '5' });
        }
        assert.equal(request.method, 'PATCH');
        assert.equal(await request.body.text(), 'deo');
        return tusResponse(204, { 'Upload-Offset': '5' });
    });

    const result = await transport.uploadVideoTus(new File(['video'], 'clip.mp4'), {
        ownerId: 'owner',
        uploadId,
        uploadUrl: null,
        signal: new AbortController().signal,
    });

    assert.deepEqual(result, { uploadId, uploadUrl, resumed: true });
    assert.deepEqual(
        transport.requests.map(({ method }) => method),
        ['HEAD', 'PATCH'],
    );
});

test('real Tus never replaces a missing pinned upload or uses URL storage', async (t) => {
    for (const status of [404, 410]) {
        const transport = await realTransport(t, () => tusResponse(status));
        const uploadUrl = new URL(uploadPath, tusEndpoint).href;

        await assert.rejects(
            transport.uploadVideoTus(new File(['video'], 'clip.mp4'), {
                ownerId: 'owner',
                uploadId,
                uploadUrl,
                signal: new AbortController().signal,
                onCheckpoint: () => Promise.resolve(),
                onProgress() {
                    assert.fail('Missing uploads cannot report progress');
                },
                onUploadAvailable() {
                    assert.fail('Missing uploads cannot become available');
                },
            }),
            { status },
        );

        assert.deepEqual(
            transport.requests.map(({ method, url }) => ({ method, url })),
            [{ method: 'HEAD', url: uploadUrl }],
        );
    }
});

test('real Tus creates once and resumes from the confirmed offset after a lost PATCH response', async (t) => {
    const uploadUrl = new URL(uploadPath, tusEndpoint).href;
    const available = [];
    let accepted = '';
    let offset = 0;
    let created = false;
    let dropResponse = true;
    const transport = await realTransport(t, async (request) => {
        assert.equal(request.headers.get('Authorization'), 'Bearer token');
        if (request.method === 'POST') {
            assert.equal(request.headers.get('X-HUD-Upload-ID'), uploadId);
            created = true;
            return tusResponse(201, { Location: uploadUrl });
        }
        assert.equal(request.url, uploadUrl);
        if (request.method === 'HEAD') {
            if (!created) return tusResponse(404);
            return tusResponse(200, { 'Upload-Offset': String(offset), 'Upload-Length': '5' });
        }
        assert.equal(request.method, 'PATCH');
        assert.equal(request.headers.get('Upload-Offset'), String(offset));
        const body = await request.body.text();
        if (dropResponse) {
            dropResponse = false;
            accepted = body.slice(0, 2);
            offset = 2;
            throw new Error('Response lost after partial acceptance');
        }
        accepted += body;
        offset += body.length;
        return tusResponse(204, { 'Upload-Offset': String(offset) });
    });

    const result = await transport.uploadVideoTus(new File(['video'], 'clip.mp4'), {
        ownerId: 'owner',
        uploadId,
        uploadUrl: null,
        signal: new AbortController().signal,
        onCheckpoint: () => Promise.resolve(),
        onProgress() {},
        onUploadAvailable: (value) => available.push(value),
    });

    assert.equal(accepted, 'video');
    assert.deepEqual(
        transport.requests.map(({ method }) => method),
        ['HEAD', 'POST', 'PATCH', 'HEAD', 'PATCH'],
    );
    assert.deepEqual(result, { uploadId, uploadUrl, resumed: true });
    assert.deepEqual(
        available.map(({ resumed }) => resumed),
        [false, true],
    );
});

test('real Tus waits for a durable creation URL before availability or PATCH', async (t) => {
    const commit = deferred();
    const checkpointStarted = deferred();
    const available = [];
    const transport = await realTransport(t, (request) => {
        if (request.method === 'HEAD') return tusResponse(404);
        if (request.method === 'POST') return tusResponse(201, { Location: uploadPath });
        return tusResponse(204, { 'Upload-Offset': '5' });
    });
    const pending = transport.uploadVideoTus(new File(['video'], 'clip.mp4'), {
        ownerId: 'owner',
        uploadId,
        uploadUrl: null,
        signal: new AbortController().signal,
        async onCheckpoint(remote) {
            assert.deepEqual(remote, {
                uploadId,
                uploadUrl: new URL(uploadPath, tusEndpoint).href,
            });
            checkpointStarted.resolve();
            await commit.promise;
        },
        onProgress() {},
        onUploadAvailable: (value) => available.push(value),
    });
    await checkpointStarted.promise;
    assert.deepEqual(
        transport.requests.map(({ method }) => method),
        ['HEAD', 'POST'],
    );
    assert.deepEqual(available, []);
    commit.resolve();
    assert.equal((await pending).uploadId, uploadId);
    assert.deepEqual(
        transport.requests.map(({ method }) => method),
        ['HEAD', 'POST', 'PATCH'],
    );
    assert.equal(available.length, 1);
});

test('a creation checkpoint failure preserves its error and never transfers bytes', async (t) => {
    const failure = new Error('Task storage failed');
    const transport = await realTransport(t, (request) =>
        request.method === 'HEAD' ? tusResponse(404) : tusResponse(201, { Location: uploadPath }),
    );
    await assert.rejects(
        transport.uploadVideoTus(new File(['video'], 'clip.mp4'), {
            ownerId: 'owner',
            uploadId,
            uploadUrl: null,
            signal: new AbortController().signal,
            onCheckpoint: () => Promise.reject(failure),
            onProgress() {},
            onUploadAvailable() {
                assert.fail('Uncommitted uploads must not be announced');
            },
        }),
        (error) => error === failure,
    );
    await nextTurn();
    assert.deepEqual(
        transport.requests.map(({ method }) => method),
        ['HEAD', 'POST'],
    );
});

test('failed remote writes block and retry saves the same location before resuming', async (t) => {
    const f = await fixture(t);
    const originalSetRemote = f.registry.setRemote.bind(f.registry);
    let writes = 0;

    t.mock.method(f.registry, 'setRemote', async (...args) => {
        writes++;
        if (writes === 1) {
            throw new f.LocalUploadStorageError(new DOMException('Full', 'QuotaExceededError'));
        }
        return originalSetRemote(...args);
    });

    const task = f.task();
    const firstAttempt = task.retryOrResume();
    await nextTurn();
    await f.announce(0);
    await firstAttempt;

    assert.equal(task.state.status, 'blocked');
    assert.equal((await f.registry.get('owner', task.localUploadId)).remote, null);

    task.requestRetry();
    const secondAttempt = task.retryOrResume();
    await nextTurn();

    assert.equal(writes, 2);
    assert.equal(f.uploads[1].options.uploadUrl, f.uploadUrl);
    assert.equal(f.uploads[1].options.endpoint, null);

    await f.announce(1);
    f.uploads[1].options.onSuccess();
    await secondAttempt;
    assert.equal(task.state.status, 'completed');
});

test('a new task can use an upload retained after completion', async (t) => {
    const f = await fixture(t);
    const first = f.task();
    const firstAttempt = first.retryOrResume();
    await nextTurn();
    await f.announce(0);
    f.uploads[0].options.onSuccess();
    await firstAttempt;

    const second = f.task();
    assert.notEqual(second.id, first.id);
    assert.equal(second.localUploadId, first.localUploadId);

    const secondAttempt = second.retryOrResume();
    await nextTurn();
    assert.equal(f.uploads[1].options.uploadUrl, f.uploadUrl);
    assert.equal(f.uploads[1].options.endpoint, null);
    await f.announce(1);
    f.uploads[1].options.onSuccess();

    assert.deepEqual(await secondAttempt, { uploadId: f.localUpload.id, resumed: true });
    assert.equal(await (await f.registry.getFile('owner', first.localUploadId)).text(), 'video');
});
