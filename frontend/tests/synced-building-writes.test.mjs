import assert from 'node:assert/strict';
import { test } from 'node:test';
import { importTypeScript } from './helpers/typescript.mjs';

async function setup(t) {
    const requests = [];
    const api = {
        ApiError: class extends Error {},
        async requestJson(path, { body, signal }) {
            requests.push({ path, body: JSON.parse(body), signal });
        },
    };
    const buildings = await importTypeScript(t, 'src/lib/buildings.ts', {
        'src/i18n/instance': { i18n: {} },
        'boot/api': { baseUrl: 'https://example.test/api' },
        'src/lib/api': api,
        'src/lib/resumableDownload': { ResumableDownload: class {} },
    });
    const writes = await importTypeScript(t, 'src/lib/syncedBuildingWrites.ts', {
        'src/lib/api': api,
        'src/lib/buildings': buildings,
    });
    return { ...writes, requests };
}

function databaseWith(building) {
    const updates = [];
    return {
        updates,
        writeTransaction: (write) =>
            write({
                getOptional: async () => building,
                execute: async (statement, parameters) => updates.push({ statement, parameters }),
            }),
    };
}

const original = { name: 'Building', address: 'Old address', latitude: 46.5, longitude: 6.5 };

test('saving edited fields preserves other fields from the latest local row', async (t) => {
    const { getBuildingChanges, saveBuildingLocally } = await setup(t);
    const patch = getBuildingChanges(original, { ...original, name: 'École', latitude: 47 });
    assert.deepEqual(patch, { name: 'École', latitude: 47 });

    const current = { ...original, address: 'Synced address', longitude: 7 };
    const db = databaseWith(current);
    assert.deepEqual(await saveBuildingLocally(db, 'building-1', patch), {
        status: 'saved',
        details: { ...current, ...patch },
    });
    assert.deepEqual(db.updates, [
        {
            statement: `UPDATE buildings
             SET name = ?, address = ?, latitude = ?, longitude = ?, search_name = ?
             WHERE id = ?`,
            parameters: ['École', 'Synced address', 47, 7, 'école', 'building-1'],
        },
    ]);
});

test('rejects a coordinate edit if the latest row no longer has the other coordinate', async (t) => {
    const { saveBuildingLocally } = await setup(t);
    const db = databaseWith({ ...original, latitude: null, longitude: null });
    assert.deepEqual(await saveBuildingLocally(db, 'building-1', { latitude: 47 }), {
        status: 'invalidDetails',
    });
    assert.deepEqual(db.updates, []);
});

test('uploads the editable delta, keeping explicit nulls and single-coordinate updates', async (t) => {
    const { uploadBuildingPatch, requests } = await setup(t);
    const { signal } = new AbortController();
    assert.deepEqual(
        await uploadBuildingPatch(
            {
                id: 'building-1',
                opData: { latitude: 47, address: null, search_name: 'private', user_id: 'other' },
            },
            signal,
        ),
        { status: 'applied' },
    );
    assert.deepEqual(requests, [
        { path: '/buildings/building-1', body: { latitude: 47, address: null }, signal },
    ]);
});

test('completes local-only changes without issuing an empty PATCH', async (t) => {
    const { uploadBuildingPatch, requests } = await setup(t);
    const result = await uploadBuildingPatch(
        { id: 'building-1', opData: { search_name: 'building' } },
        new AbortController().signal,
    );
    assert.deepEqual(result, { status: 'applied' });
    assert.deepEqual(requests, []);
});
