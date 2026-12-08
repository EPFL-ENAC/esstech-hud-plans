import { useMutation } from '@pinia/colada';
import { usePowerSync } from '@powersync/vue';
import { ApiError } from 'src/lib/api';
import { getAuthSubject } from 'src/lib/auth';
import { FilesRegistry } from 'src/lib/filesRegistry';

export function useScheduleUploadMutation() {
    const database = usePowerSync()?.value;
    const subject = getAuthSubject();
    const files = new FilesRegistry();

    function requireOwner(): string {
        if (subject === null || getAuthSubject() !== subject) {
            throw new ApiError('Upload account has changed', 401, null);
        }

        return subject;
    }

    return useMutation<string, File, unknown>({
        mutation: async (file) => {
            const ownerId = requireOwner();
            if (!database) {
                throw new Error('PowerSync database is unavailable.');
            }

            const fileId = crypto.randomUUID();
            await files.save(ownerId, fileId, file);

            try {
                requireOwner();
                await database.execute(
                    `INSERT INTO scheduled_uploads (id, file_id, filename, size_bytes, created_at)
                     VALUES (?, ?, ?, ?, ?)`,
                    [fileId, fileId, file.name, file.size, new Date().toISOString()],
                );
            } catch (error) {
                await files.remove(ownerId, fileId).catch((cleanupError: unknown) => {
                    console.warn('Could not remove the unscheduled file', cleanupError);
                });
                throw error;
            }

            return fileId;
        },
    });
}
