import assert from 'node:assert/strict';
import { getEventListeners } from 'node:events';
import { setImmediate as nextTurn } from 'node:timers/promises';
import { test } from 'node:test';
import { deferred, importTypeScript } from './helpers/typescript.mjs';

const tusEndpoint = 'https://hud.test/tus/files/';
const previousId = 'aabbccdd-0011-4233-8444-556677889900';
const previousUrl = `${tusEndpoint}${previousId.replaceAll('-', '')}`;

class ApiError extends Error {
    constructor(message, status, body) {
        super(message);
        this.status = status;
        this.body = body;
    }
}

class DetailedError extends Error {
    originalResponse = { getStatus: () => 401 };
}

async function fixture(t, behavior = {}) {
    const lookup = deferred();
    const uploads = [];
    let token = 'first-token';
    let subject = 'user-a';
    class Upload {
        url = null;
        starts = 0;
        resumes = [];
        aborts = [];
        constructor(file, options) {
            this.file = file;
            this.options = options;
            uploads.push(this);
        }
        findPreviousUploads() {
            if (behavior.lookupThrows) throw behavior.lookupThrows;
            return lookup.promise;
        }
        resumeFromPreviousUpload(previous) {
            this.resumes.push(previous);
            this.url = previous.uploadUrl;
            if (behavior.resumeThrows) throw behavior.resumeThrows;
        }
        start() {
            this.starts++;
            this.url ??= this.options.uploadUrl;
            if (behavior.startThrows) throw behavior.startThrows;
        }
        abort(terminate) {
            this.aborts.push(terminate);
            if (behavior.abortThrows) throw behavior.abortThrows;
            return behavior.abortRejects
                ? Promise.reject(behavior.abortRejects)
                : Promise.resolve();
        }
    }
    const identity = await importTypeScript(t, 'src/lib/utils/tusUploadId.ts', {
        'src/boot/api': { tusEndpoint },
    });
    const { uploadVideoResumable } = await importTypeScript(t, 'src/lib/utils/tusUpload.ts', {
        'tus-js-client': { Upload, DetailedError },
        'src/boot/api': { tusEndpoint },
        'src/lib/auth': { getAccessToken: () => token, getAuthSubject: () => subject },
        'src/lib/api': { ApiError },
        './tusUploadId': identity,
    });
    return {
        lookup,
        uploads,
        uploadId: (index) => identity.tusUploadIdFromUrl(uploads[index].url),
        upload: (opts) => uploadVideoResumable(behavior.file ?? { name: 'scan.mp4' }, opts),
        setToken: (value) => (token = value),
        setSubject: (value) => (subject = value),
    };
}

test('pre-aborted signals reject before constructing an upload', async (t) => {
    const f = await fixture(t);
    const controller = new AbortController();
    controller.abort();
    await assert.rejects(f.upload({ signal: controller.signal }), { name: 'AbortError' });
    assert.equal(f.uploads.length, 0);
});

for (const lookupFails of [false, true]) {
    test(`abort during lookup never starts or resumes (lookup fails: ${lookupFails})`, async (t) => {
        const f = await fixture(t);
        const controller = new AbortController();
        const progress = [];
        let resumes = 0;
        const promise = f.upload({
            signal: controller.signal,
            onProgress: (value) => progress.push(value),
            onResumed: () => resumes++,
        });
        controller.abort();
        await assert.rejects(promise, { name: 'AbortError' });
        if (lookupFails) f.lookup.reject(new Error('Storage unavailable'));
        else f.lookup.resolve([{ uploadUrl: 'previous-upload' }]);
        await nextTurn();
        const upload = f.uploads[0];
        upload.options.onProgress(10, 20);
        upload.options.onSuccess();
        upload.options.onError(new Error('Late error'));
        assert.equal(upload.starts, 0);
        assert.deepEqual(upload.resumes, []);
        assert.deepEqual(upload.aborts, [false]);
        assert.deepEqual(progress, []);
        assert.equal(resumes, 0);
        assert.equal(getEventListeners(controller.signal, 'abort').length, 0);
    });
}

test('active abort pauses once and suppresses late callbacks', async (t) => {
    const f = await fixture(t);
    const controller = new AbortController();
    const progress = [];
    const promise = f.upload({
        signal: controller.signal,
        onProgress: (value) => progress.push(value),
    });
    f.lookup.resolve([]);
    await nextTurn();
    const upload = f.uploads[0];
    upload.options.onProgress(10, 0);
    controller.abort();
    controller.abort();
    await assert.rejects(promise, { name: 'AbortError' });
    upload.options.onProgress(20, 100);
    upload.options.onSuccess();
    upload.options.onError(new DetailedError('Late error'));
    assert.equal(upload.starts, 1);
    assert.deepEqual(upload.aborts, [false]);
    assert.deepEqual(progress, [{ loaded: 10, total: 0 }]);
});

for (const failure of ['abortThrows', 'abortRejects']) {
    test(`${failure} is logged without replacing AbortError or leaking rejection`, async (t) => {
        const cleanupError = new Error('Could not stop transport');
        const warn = t.mock.method(console, 'warn', () => {});
        const f = await fixture(t, { [failure]: cleanupError });
        const controller = new AbortController();
        const promise = f.upload({ signal: controller.signal });
        controller.abort();
        await assert.rejects(promise, { name: 'AbortError' });
        f.lookup.resolve([]);
        await nextTurn();
        assert.equal(warn.mock.callCount(), 1);
        assert.equal(warn.mock.calls[0].arguments[1], cleanupError);
        assert.equal(f.uploads[0].starts, 0);
    });
}

for (const outcome of ['success', 'error', 'missing-location']) {
    test(`${outcome} removes the abort listener and ignores later events`, async (t) => {
        const f = await fixture(t);
        const controller = new AbortController();
        const progress = [];
        const promise = f.upload({
            signal: controller.signal,
            onProgress: (value) => progress.push(value),
        });
        f.lookup.resolve([]);
        await nextTurn();
        const upload = f.uploads[0];
        assert.equal(getEventListeners(controller.signal, 'abort').length, 1);
        if (outcome === 'success') {
            upload.options.onSuccess();
            assert.deepEqual(await promise, { uploadId: f.uploadId(0), resumed: false });
        } else if (outcome === 'error') {
            upload.options.onError(new DetailedError('Unauthorized'));
            await assert.rejects(promise, { status: 401 });
        } else {
            upload.url = null;
            upload.options.onSuccess();
            await assert.rejects(promise, { message: 'Upload completed without a location' });
        }
        assert.equal(getEventListeners(controller.signal, 'abort').length, 0);
        controller.abort();
        upload.options.onProgress(100, 100);
        upload.options.onSuccess();
        assert.deepEqual(upload.aborts, []);
        assert.deepEqual(progress, []);
    });
}

test('lookup failure falls back to one fresh upload', async (t) => {
    const f = await fixture(t);
    const promise = f.upload();
    f.lookup.reject(new Error('Storage unavailable'));
    await nextTurn();
    const upload = f.uploads[0];
    assert.equal(upload.starts, 1);
    assert.deepEqual(upload.resumes, []);
    upload.options.onSuccess();
    assert.deepEqual(await promise, { uploadId: f.uploadId(0), resumed: false });
});

for (const failure of ['startThrows', 'resumeThrows']) {
    test(`${failure} rejects without retrying startup and removes the listener`, async (t) => {
        const error = new Error('Startup failed');
        const f = await fixture(t, { [failure]: error });
        const controller = new AbortController();
        const promise = f.upload({ signal: controller.signal });
        f.lookup.resolve(failure === 'resumeThrows' ? [{ uploadUrl: previousUrl }] : []);
        await assert.rejects(promise, (received) => received === error);
        assert.equal(f.uploads[0].starts, failure === 'startThrows' ? 1 : 0);
        assert.equal(getEventListeners(controller.signal, 'abort').length, 0);
        controller.abort();
        assert.deepEqual(f.uploads[0].aborts, []);
    });
}

test('resuming retains transport settings and reads the token per request', async (t) => {
    const f = await fixture(t);
    let resumed = 0;
    const promise = f.upload({ onResumed: () => resumed++ });
    const previous = { uploadUrl: previousUrl };
    f.lookup.resolve([previous]);
    await nextTurn();
    const upload = f.uploads[0];
    assert.deepEqual(upload.resumes, [previous]);
    assert.equal(resumed, 1);
    assert.equal(upload.options.chunkSize, 64 * 1024 * 1024);
    assert.deepEqual(upload.options.retryDelays, [0, 1000, 3000, 5000, 10000, 20000]);
    assert.deepEqual(upload.options.metadata, { filename: 'scan.mp4', filetype: undefined });
    assert.equal(upload.options.removeFingerprintOnSuccess, true);
    const headers = [];
    const request = { getMethod: () => 'PATCH', setHeader: (...args) => headers.push(args) };
    upload.options.onBeforeRequest(request);
    f.setToken('refreshed-token');
    upload.options.onBeforeRequest(request);
    assert.deepEqual(headers, [
        ['Authorization', 'Bearer first-token'],
        ['Authorization', 'Bearer refreshed-token'],
    ]);
    upload.options.onSuccess();
    assert.deepEqual(await promise, { uploadId: previousId, resumed: true });
});

test('abort from the resume callback prevents startup', async (t) => {
    const f = await fixture(t);
    const controller = new AbortController();
    const promise = f.upload({
        signal: controller.signal,
        onResumed: () => controller.abort(),
    });
    f.lookup.resolve([{ uploadUrl: previousUrl }]);
    await assert.rejects(promise, { name: 'AbortError' });
    assert.equal(f.uploads[0].starts, 0);
});

test('scoped fingerprints include the account, endpoint, and file attributes', async (t) => {
    const f = await fixture(t, {
        file: { name: 'scan.mp4', type: 'video/mp4', size: 1234, lastModified: 42 },
    });
    const first = f.upload({ subject: 'user-a' });
    f.lookup.resolve([]);
    await nextTurn();
    const a = await f.uploads[0].options.fingerprint();
    assert.deepEqual(JSON.parse(a), [
        'hud-upload',
        'user-a',
        'https://hud.test/tus/files/',
        'scan.mp4',
        'video/mp4',
        1234,
        42,
    ]);
    f.uploads[0].options.onSuccess();
    await first;
    f.setSubject('user-b');
    const second = f.upload({ subject: 'user-b' });
    await nextTurn();
    const b = await f.uploads[1].options.fingerprint();
    assert.notEqual(a, b);
    f.uploads[1].options.onSuccess();
    await second;
    const legacy = f.upload();
    assert.equal(f.uploads[2].options.fingerprint, undefined);
    await nextTurn();
    f.uploads[2].options.onSuccess();
    await legacy;
});

for (const changedSubject of [null, 'user-b']) {
    test(`account change to ${changedSubject} stops requests without terminating`, async (t) => {
        const f = await fixture(t);
        const promise = f.upload({ subject: 'user-a' });
        f.lookup.resolve([]);
        await nextTurn();
        const upload = f.uploads[0];
        const headers = [];
        const request = { getMethod: () => 'PATCH', setHeader: (...args) => headers.push(args) };
        upload.options.onBeforeRequest(request);
        f.setToken('refreshed-token');
        upload.options.onBeforeRequest(request);
        f.setSubject(changedSubject);
        assert.throws(() => upload.options.onBeforeRequest(request), { status: 401 });
        await assert.rejects(promise, { status: 401 });
        assert.deepEqual(upload.aborts, [false]);
        assert.deepEqual(headers, [
            ['Authorization', 'Bearer first-token'],
            ['Authorization', 'Bearer refreshed-token'],
        ]);
        upload.options.onSuccess();
    });
}

test('account change while looking up a previous upload never starts it', async (t) => {
    const f = await fixture(t);
    const promise = f.upload({ subject: 'user-a' });
    f.setSubject('user-b');
    f.lookup.resolve([{ uploadUrl: 'old-upload' }]);
    await assert.rejects(promise, { status: 401 });
    assert.equal(f.uploads[0].starts, 0);
    assert.deepEqual(f.uploads[0].resumes, []);
});

for (const settlement of ['success', 'error', 'abort']) {
    test(`active resume URLs are reserved until ${settlement}`, async (t) => {
        const f = await fixture(t);
        const controller = new AbortController();
        const previous = { uploadUrl: previousUrl };
        const first = f.upload({ signal: controller.signal });
        f.lookup.resolve([previous]);
        await nextTurn();
        const second = f.upload();
        await nextTurn();
        assert.deepEqual(f.uploads[0].resumes, [previous]);
        assert.deepEqual(f.uploads[1].resumes, []);
        if (settlement === 'success') {
            f.uploads[0].options.onSuccess();
            await first;
        } else {
            if (settlement === 'error') f.uploads[0].options.onError(new DetailedError('Failure'));
            else controller.abort();
            await assert.rejects(first);
        }
        const third = f.upload();
        await nextTurn();
        assert.deepEqual(f.uploads[2].resumes, [previous]);
        f.uploads[1].options.onSuccess();
        f.uploads[2].options.onSuccess();
        await Promise.all([second, third]);
    });
}

test('a newly created upload reserves its URL and reports availability once per callback', async (t) => {
    const f = await fixture(t);
    let available = 0;
    const first = f.upload({ onUploadAvailable: () => available++ });
    f.lookup.resolve([]);
    await nextTurn();
    f.uploads[0].options.onUploadUrlAvailable();
    assert.equal(available, 1);
    f.lookup.promise = Promise.resolve([{ uploadUrl: f.uploads[0].url }]);
    const second = f.upload();
    await nextTurn();
    assert.deepEqual(f.uploads[1].resumes, []);
    f.uploads[0].options.onSuccess();
    f.uploads[0].options.onUploadUrlAvailable();
    assert.equal(available, 1);
    f.uploads[1].options.onSuccess();
    await Promise.all([first, second]);
});

for (const resumed of [false, true]) {
    test(`availability delivers the ID before completion (resumed: ${resumed})`, async (t) => {
        const f = await fixture(t);
        const available = [];
        let complete = false;
        const promise = f.upload({ onUploadAvailable: (id) => available.push(id) });
        void promise.then(() => {
            complete = true;
        });
        f.lookup.resolve(resumed ? [{ uploadUrl: previousUrl }] : []);
        await nextTurn();
        f.uploads[0].options.onUploadUrlAvailable();
        assert.deepEqual(available, [f.uploadId(0)]);
        assert.equal(complete, false);
        f.uploads[0].options.onSuccess();
        assert.deepEqual(await promise, { uploadId: f.uploadId(0), resumed });
    });
}

for (const url of [null, 'https://hud.test/tus/files/']) {
    test(`availability rejects a missing ID (${url}) without reporting it`, async (t) => {
        const f = await fixture(t);
        const available = [];
        const promise = f.upload({ onUploadAvailable: (id) => available.push(id) });
        const failure = assert.rejects(promise, { message: 'Upload has no location ID' });
        f.lookup.resolve([]);
        await nextTurn();
        f.uploads[0].url = url;
        f.uploads[0].options.onUploadUrlAvailable();
        await failure;
        assert.deepEqual(available, []);
        assert.deepEqual(f.uploads[0].aborts, [false]);
    });
}
