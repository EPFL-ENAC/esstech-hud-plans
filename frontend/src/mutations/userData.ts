import { useMutation } from '@pinia/colada';
import { usePowerSync } from '@powersync/vue';
import type { CommonPowerSyncDatabase } from '@powersync/web';
import { getAuthSubject, logout } from 'src/lib/auth';
import { deleteAllData } from 'src/lib/buildings';
import { FilesRegistry } from 'src/lib/filesRegistry';
import { useUploadManager } from 'src/stores/uploadManager';

interface DeletionState {
    running: boolean;
    serverDeleted: boolean;
}

const deletions = new WeakMap<CommonPowerSyncDatabase, DeletionState>();

export function useDeleteAllDataMutation() {
    const db = usePowerSync()?.value;
    const ownerId = getAuthSubject();
    const uploads = useUploadManager();
    const files = new FilesRegistry();

    return useMutation<void, void, unknown>({
        async mutation() {
            if (!db || !ownerId || getAuthSubject() !== ownerId) {
                throw new Error('The deletion session is unavailable.');
            }

            const deletion = deletions.get(db) ?? { running: false, serverDeleted: false };
            if (deletion.running) throw new Error('Data deletion is already running.');

            deletions.set(db, deletion);
            deletion.running = true;

            try {
                await uploads.pause();

                if (!deletion.serverDeleted) {
                    if (getAuthSubject() !== ownerId) {
                        throw new Error('The deletion account has changed.');
                    }

                    await deleteAllData();
                    deletion.serverDeleted = true;
                }

                await db.disconnectAndClear();
                await files.removeForOwner(ownerId);

                if (getAuthSubject() === ownerId) logout();
            } catch (error) {
                if (!deletion.serverDeleted && getAuthSubject() === ownerId) {
                    uploads.resume();
                }
                throw error;
            } finally {
                deletion.running = false;
            }
        },
    });
}
