import type { CommonPowerSyncDatabase } from '@powersync/web';
import { getAuthSubject } from 'src/lib/auth';
import type { FilesRegistry } from 'src/lib/filesRegistry';
import { uploadVideoTus } from 'src/lib/utils/taskTusUpload';

export interface ScheduledUpload {
    id: string;
    file_id: string;
    filename: string;
    size_bytes: number;
    created_at: string;
}

export type ProcessUploadResult =
    | { status: 'uploaded' }
    | { status: 'already_processed' }
    | { status: 'uploaded_with_cleanup_error'; error: unknown };

export class UploaderService {
    constructor(
        private readonly database: CommonPowerSyncDatabase,
        private readonly ownerId: string,
        private readonly files: FilesRegistry,
    ) {}

    async add(file: File): Promise<ScheduledUpload> {
        this.requireOwner();
        if (file.size <= 0) {
            throw new Error('Upload file is empty.');
        }

        const id = crypto.randomUUID();
        const row: ScheduledUpload = {
            id,
            file_id: id,
            filename: file.name,
            size_bytes: file.size,
            created_at: new Date().toISOString(),
        };

        await this.files.save(this.ownerId, row.file_id, file);
        try {
            this.requireOwner();
            await this.database.execute(
                `INSERT INTO scheduled_uploads (id, file_id, filename, size_bytes, created_at)
                 VALUES (?, ?, ?, ?, ?)`,
                [row.id, row.file_id, row.filename, row.size_bytes, row.created_at],
            );
        } catch (error) {
            try {
                await this.files.remove(this.ownerId, row.file_id);
            } catch (cleanupError) {
                throw new AggregateError(
                    [error, cleanupError],
                    'Could not queue the upload or remove its local file.',
                );
            }
            throw error;
        }

        return row;
    }

    async list(): Promise<ScheduledUpload[]> {
        this.requireOwner();
        const rows = await this.database.getAll<ScheduledUpload>(
            `SELECT id, file_id, filename, size_bytes, created_at
             FROM scheduled_uploads
             ORDER BY created_at ASC, id ASC`,
        );
        this.requireOwner();
        return rows;
    }

    async process(row: ScheduledUpload, signal: AbortSignal): Promise<ProcessUploadResult> {
        this.requireOwner();

        return navigator.locks.request(
            `hud-scheduled-upload:${this.ownerId}:${row.id}`,
            { signal },
            async (): Promise<ProcessUploadResult> => {
                signal.throwIfAborted();
                this.requireOwner();

                const queued = await this.database.getOptional<{ id: string }>(
                    'SELECT id FROM scheduled_uploads WHERE id = ?',
                    [row.id],
                );
                if (queued === null) return { status: 'already_processed' };

                const file = await this.files.get(this.ownerId, row.file_id);
                signal.throwIfAborted();
                this.requireOwner();

                if (file === null) {
                    throw new Error('Scheduled upload file is missing.');
                }
                if (file.size <= 0 || file.size !== row.size_bytes || file.name !== row.filename) {
                    throw new Error('Scheduled upload file does not match the queue row.');
                }

                await uploadVideoTus(file, {
                    ownerId: this.ownerId,
                    uploadId: row.id,
                    uploadUrl: null,
                    signal,
                });

                signal.throwIfAborted();
                this.requireOwner();
                await this.database.execute('DELETE FROM scheduled_uploads WHERE id = ?', [row.id]);

                try {
                    await this.files.remove(this.ownerId, row.file_id);
                } catch (error) {
                    return { status: 'uploaded_with_cleanup_error', error };
                }

                return { status: 'uploaded' };
            },
        );
    }

    private requireOwner(): void {
        if (getAuthSubject() !== this.ownerId) {
            throw new Error('Upload account has changed.');
        }
    }
}
