import assert from 'node:assert/strict';
import { test } from 'node:test';
import { importTypeScript } from './helpers/typescript.mjs';

async function setup(t, entries) {
    const { uploadNextTransaction } = await importTypeScript(t, 'src/lib/powerSyncUpload.ts', {});
    const events = [];
    const controller = new AbortController();
    let queued = true;
    const db = {
        async getNextCrudTransaction() {
            if (!queued) return null;
            return {
                crud: entries,
                async complete() {
                    events.push('complete');
                    queued = false;
                },
            };
        },
    };
    const session = {
        signal: controller.signal,
        isCurrent: () => !controller.signal.aborted,
        onRejected: (messageKey) => events.push(messageKey),
    };
    return {
        controller,
        events,
        isQueued: () => queued,
        upload: (handlers) => uploadNextTransaction(db, handlers, session),
    };
}

const buildingPatch = { table: 'buildings', op: 'PATCH', id: 'building-1' };
const notePut = { table: 'notes', op: 'PUT', id: 'note-1' };

test('dispatches by table and operation and reports rejections after completing', async (t) => {
    const { upload, events, controller, isQueued } = await setup(t, [buildingPatch, notePut]);
    await upload(
        new Map([
            [
                'buildings',
                {
                    PATCH: async (entry, signal) => {
                        assert.equal(signal, controller.signal);
                        events.push(entry.id);
                        return { status: 'rejected', messageKey: 'buildings.errors.unavailable' };
                    },
                },
            ],
            [
                'notes',
                {
                    PUT: async (entry) => {
                        events.push(entry.id);
                        return { status: 'applied' };
                    },
                },
            ],
        ]),
    );
    assert.deepEqual(events, ['building-1', 'note-1', 'complete', 'buildings.errors.unavailable']);
    assert.equal(isQueued(), false);
});

test('resolves every handler before dispatching a transaction', async (t) => {
    const { upload, events, isQueued } = await setup(t, [buildingPatch, notePut]);
    const handlers = new Map([
        ['buildings', { PATCH: async () => events.push('sent') }],
        ['notes', { PATCH: async () => events.push('sent') }],
    ]);
    await assert.rejects(upload(handlers), /No PowerSync upload handler for notes PUT/);
    assert.deepEqual(events, []);
    assert.equal(isQueued(), true);
});

test('a rejected building PUT skips its dependent reconstruction and notifies once', async (t) => {
    const building = { table: 'buildings', op: 'PUT', id: 'building-1' };
    const reconstruction = {
        table: 'reconstructions',
        op: 'PUT',
        id: 'reconstruction-1',
        opData: { building_id: building.id, upload_id: 'upload-1', settings: '{}' },
    };
    const { upload, events, isQueued } = await setup(t, [building, reconstruction]);
    const { uploadReconstructionPut } = await importTypeScript(
        t,
        'src/lib/syncedReconstructionWrites.ts',
        {
            '@powersync/web': { UpdateType: { PUT: 'PUT' } },
            'src/lib/api': {
                ApiError: class extends Error {},
                requestJson() {
                    assert.fail('The dependent PUT must not be sent');
                },
            },
            'src/lib/buildings': { deleteReconstruction: () => assert.fail('Unexpected delete') },
        },
    );
    await upload(
        new Map([
            [
                'buildings',
                {
                    PUT: async () => ({
                        status: 'rejected',
                        messageKey: 'buildings.errors.unavailable',
                    }),
                },
            ],
            ['reconstructions', { PUT: uploadReconstructionPut }],
        ]),
    );
    assert.deepEqual(events, ['complete', 'buildings.errors.unavailable']);
    assert.equal(isQueued(), false);
});

test('routes deletion-only reconstruction patches and retries transient failures', async (t) => {
    const now = '2026-12-11T12:00:00.000Z';
    const patch = {
        table: 'reconstructions',
        op: 'PATCH',
        previousValues: { building_id: 'building-1' },
    };
    const { upload, events, controller, isQueued } = await setup(t, [
        {
            ...patch,
            id: 'mixed',
            opData: { deleted_at: now, status: 'completed' },
        },
        {
            ...patch,
            id: 'deletion',
            opData: { deleted_at: now },
        },
        {
            ...patch,
            id: 'deletion-with-update-time',
            opData: { deleted_at: now, updated_at: now },
        },
    ]);
    class ApiError extends Error {
        constructor(status) {
            super(`HTTP ${status}`);
            this.status = status;
        }
    }

    const responses = [503, 404, 204];
    const requests = [];
    const { uploadReconstructionPatch } = await importTypeScript(
        t,
        'src/lib/syncedReconstructionWrites.ts',
        {
            '@powersync/web': { UpdateType: { PUT: 'PUT' } },
            'src/lib/api': {
                ApiError,
                requestJson: () => assert.fail('Unexpected PUT'),
            },
            'src/lib/buildings': {
                async deleteReconstruction(buildingId, reconstructionId, signal) {
                    requests.push([buildingId, reconstructionId, signal]);
                    const status = responses.shift();
                    if (status !== 204) throw new ApiError(status);
                    return null;
                },
            },
        },
    );
    const handlers = new Map([['reconstructions', { PATCH: uploadReconstructionPatch }]]);

    await assert.rejects(upload(handlers), { status: 503 });
    assert.equal(isQueued(), true);

    await upload(handlers);
    assert.equal(isQueued(), false);
    assert.deepEqual(events, ['complete', 'powerSync.uploadFailed']);
    assert.deepEqual(requests, [
        ['building-1', 'deletion', controller.signal],
        ['building-1', 'deletion', controller.signal],
        ['building-1', 'deletion-with-update-time', controller.signal],
    ]);
});

test('retains a failed transaction and replays its entries in order', async (t) => {
    const { upload, events, isQueued } = await setup(t, [buildingPatch, notePut]);
    let fail = true;
    const handlers = new Map([
        [
            'buildings',
            {
                PATCH: async (entry) => {
                    events.push(entry.id);
                    return { status: 'applied' };
                },
            },
        ],
        [
            'notes',
            {
                PUT: async (entry) => {
                    events.push(entry.id);
                    if (fail) throw new Error('Unavailable');
                    return { status: 'applied' };
                },
            },
        ],
    ]);
    await assert.rejects(upload(handlers), /Unavailable/);
    assert.deepEqual(events, ['building-1', 'note-1']);
    assert.equal(isQueued(), true);
    fail = false;
    await upload(handlers);
    assert.deepEqual(events, ['building-1', 'note-1', 'building-1', 'note-1', 'complete']);
    assert.equal(isQueued(), false);
});

test('leaves the transaction queued if the account changes during upload', async (t) => {
    const { upload, events, controller, isQueued } = await setup(t, [buildingPatch, notePut]);
    await upload(
        new Map([
            [
                'buildings',
                {
                    PATCH: async (entry) => {
                        events.push(entry.id);
                        controller.abort();
                        return { status: 'applied' };
                    },
                },
            ],
            ['notes', { PUT: async () => events.push('sent') }],
        ]),
    );
    assert.deepEqual(events, ['building-1']);
    assert.equal(isQueued(), true);
});
