import { providePowerSync } from '@powersync/vue';
import type { PowerSyncDatabase } from '@powersync/web';
import { onBeforeUnmount, onMounted, readonly, ref } from 'vue';
import { useAuthentication } from 'src/composables/useAuthentication';
import { FilesRegistry } from 'src/lib/filesRegistry';
import { Connector, openPowerSync } from 'src/lib/powersync';
import { UploaderService } from 'src/lib/uploaderService';
import { useUploadManager } from 'src/stores/uploadManager';

interface PowerSyncSessionOptions {
    onSessionEnd: (nextOwnerId: string | null) => void;
    onUploadRejected: (messageKey: string) => void;
}

export function usePowerSyncSessionAndProvide({
    onSessionEnd,
    onUploadRejected,
}: PowerSyncSessionOptions) {
    const uploadManager = useUploadManager();
    const lifetime = new AbortController();
    const hasDatabase = ref(false);
    const startupFailed = ref(false);
    let db: PowerSyncDatabase | null = null;
    let detachUploads: (() => void) | undefined;

    const auth = useAuthentication({
        onChange(current) {
            const nextOwnerId = current.isAuthenticated ? current.ownerId : null;
            if (ownerId === null || nextOwnerId === ownerId || lifetime.signal.aborted) return;

            stop();
            onSessionEnd(nextOwnerId);
        },
    });
    const ownerId = auth.isAuthenticated.value ? auth.ownerId.value : null;

    if (ownerId !== null) {
        try {
            db = openPowerSync(ownerId);
        } catch {
            startupFailed.value = true;
        }

        if (db) {
            providePowerSync(db);
            detachUploads = uploadManager.attach(
                new UploaderService(db, ownerId, new FilesRegistry()),
            );
            hasDatabase.value = true;
        }
    }

    onMounted(() => {
        if (lifetime.signal.aborted) return;

        if (ownerId === null) {
            onSessionEnd(null);
            return;
        }
        if (!db) return;

        const connector = new Connector(ownerId, lifetime.signal, onUploadRejected);
        void db.connect(connector).catch(() => {
            if (!lifetime.signal.aborted) startupFailed.value = true;
        });
    });

    function stop(): void {
        if (lifetime.signal.aborted) return;

        lifetime.abort();
        detachUploads?.();
        hasDatabase.value = false;
        void db?.close().catch(() => console.error('Could not close PowerSync'));
    }

    onBeforeUnmount(stop);

    return {
        hasDatabase: readonly(hasDatabase),
        startupFailed: readonly(startupFailed),
    };
}
