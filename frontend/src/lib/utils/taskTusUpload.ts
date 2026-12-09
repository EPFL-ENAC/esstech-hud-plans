import { DetailedError, Upload } from 'tus-js-client';
import { ApiError } from 'src/lib/api';
import { getAccessToken, getAuthSubject } from 'src/lib/auth';
import type { RemoteUpload } from 'src/lib/localUploadsRegistry';
import type { FetchProgress } from './fetchProgress';
import {
    normalizeTusUploadId,
    requireTusUploadLocation,
    TUS_UPLOAD_ID_HEADER,
    tusCreationUrl,
    tusUploadUrl,
} from './tusUploadId';

const UPLOAD_CHUNK_BYTES = 64 * 1024 * 1024;
const UPLOAD_RETRY_DELAYS = [0, 1000, 3000, 5000, 10000, 20000];

export interface TusUploadResult extends RemoteUpload {
    resumed: boolean;
}

export interface TaskTusUploadOptions {
    ownerId: string;
    uploadId: string;
    uploadUrl: string | null;
    signal: AbortSignal;
    onCheckpoint?: (remote: RemoteUpload) => Promise<void>;
    onProgress?: (progress: FetchProgress) => void;
    onUploadAvailable?: (upload: TusUploadResult) => void;
}

export async function uploadVideoTus(
    file: File,
    {
        ownerId,
        uploadId: requestedId,
        uploadUrl,
        signal,
        onCheckpoint,
        onProgress,
        onUploadAvailable,
    }: TaskTusUploadOptions,
): Promise<TusUploadResult> {
    signal.throwIfAborted();
    const uploadId = normalizeTusUploadId(requestedId);
    if (uploadId === null) throw new Error('Invalid upload ID');
    if (uploadUrl !== null) requireTusUploadLocation(uploadUrl, uploadId);

    return new Promise((resolve, reject) => {
        let settled = false;
        let resumed = uploadUrl !== null;
        let registered = uploadUrl !== null;

        async function fail(error: unknown): Promise<void> {
            if (settled) return;

            // Suppress callbacks before stopping the transport.
            settled = true;
            signal.removeEventListener('abort', onAbort);

            try {
                // Pause locally without deleting the server upload.
                await upload.abort(false);
            } catch (cleanupError) {
                console.warn('Could not pause video upload', cleanupError);
            }

            reject(
                error instanceof Error ? error : new Error('Video upload failed', { cause: error }),
            );
        }

        function onAbort(): void {
            void fail(new DOMException('Aborted', 'AbortError'));
        }

        function isActive(): boolean {
            if (settled) return false;

            if (getAuthSubject() !== ownerId) {
                void fail(new ApiError('Upload account has changed', 401, null));
                return false;
            }

            return true;
        }

        const readResult = (): TusUploadResult => ({
            uploadId,
            uploadUrl: requireTusUploadLocation(upload.url, uploadId),
            resumed,
        });

        const upload = new Upload(file, {
            endpoint: null,
            uploadUrl: uploadUrl ?? tusUploadUrl(uploadId),
            chunkSize: UPLOAD_CHUNK_BYTES,
            retryDelays: UPLOAD_RETRY_DELAYS,
            metadata: {
                filename: file.name,
                filetype: file.type,
            },
            fingerprint: () => Promise.resolve(''),
            storeFingerprintForResuming: false,
            removeFingerprintOnSuccess: false,
            onBeforeRequest: (request) => {
                if (!isActive()) {
                    throw new DOMException('Aborted', 'AbortError');
                }

                if (request.getMethod() === 'POST') {
                    request.setHeader(TUS_UPLOAD_ID_HEADER, uploadId);
                }

                // Read the current token for every request.
                const token = getAccessToken();
                if (token) {
                    request.setHeader('Authorization', `Bearer ${token}`);
                }
            },
            onAfterResponse: async (request, response) => {
                if (!isActive()) return;
                const method = request.getMethod();
                const status = response.getStatus();
                const succeeded = status >= 200 && status < 300;
                if (method === 'HEAD') {
                    upload.options.endpoint =
                        !registered && status === 404 ? tusCreationUrl() : null;
                    if (succeeded) resumed = true;
                }
                if (registered || !succeeded || (method !== 'HEAD' && method !== 'POST')) return;

                try {
                    const location =
                        method === 'POST' ? response.getHeader('Location') : request.getURL();
                    const url = requireTusUploadLocation(location, uploadId, request.getURL());
                    await onCheckpoint?.({ uploadId, uploadUrl: url });
                    registered = true;
                } catch (error) {
                    // Settle with the original persistence error, not Tus's wrapper.
                    await fail(error);
                    throw error;
                }
                if (!isActive()) throw new DOMException('Aborted', 'AbortError');
            },
            onUploadUrlAvailable: () => {
                if (!isActive()) return;

                try {
                    const result = readResult();

                    // Tus must not create a replacement if resuming fails.
                    upload.options.endpoint = null;
                    onUploadAvailable?.(result);
                } catch (error) {
                    void fail(error);
                }
            },
            onProgress: (loaded, total) => {
                if (!isActive()) return;
                onProgress?.({ loaded, total });
            },
            onSuccess: () => {
                if (!isActive()) return;

                try {
                    const result = readResult();
                    settled = true;
                    signal.removeEventListener('abort', onAbort);
                    resolve(result);
                } catch (error) {
                    void fail(error);
                }
            },
            onError: (error) => {
                if (!(error instanceof DetailedError)) {
                    void fail(error);
                    return;
                }

                const status = error.originalResponse?.getStatus() ?? 0;
                if (status === 409 && error.originalRequest?.getMethod() === 'POST') {
                    void fail(
                        new Error('Upload ID is already registered. Start a new upload.', {
                            cause: error,
                        }),
                    );
                    return;
                }
                void fail(new ApiError(`Upload failed: ${error.message}`, status, null));
            },
        });

        signal.addEventListener('abort', onAbort, { once: true });

        // Cover interruption during transport construction.
        if (signal.aborted) {
            onAbort();
        } else if (isActive()) {
            try {
                upload.start();
            } catch (error) {
                void fail(error);
            }
        }
    });
}
