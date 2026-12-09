import { defineStore } from 'pinia';
import { onScopeDispose } from 'vue';
import { useOnlineConnection } from 'src/composables/useOnlineConnection';
import type { ScheduledUpload, UploaderService } from 'src/lib/uploaderService';

interface UploadSession {
    service: UploaderService;
    controller: AbortController;
}

export const useUploadManager = defineStore('uploadManager', () => {
    let activeSession: UploadSession | null = null;

    const { isOnline } = useOnlineConnection({
        onOnline() {
            if (activeSession) void drain(activeSession);
        },
    });

    function attach(service: UploaderService): () => void {
        if (activeSession) detach(activeSession);

        const session = { service, controller: new AbortController() };
        activeSession = session;
        void drain(session);

        return () => detach(session);
    }

    function detach(session: UploadSession): void {
        if (activeSession === session) activeSession = null;
        session.controller.abort();
    }

    async function scheduleUpload(file: File): Promise<string> {
        const session = activeSession;
        if (!session) throw new Error('The upload session is unavailable.');

        const row = await session.service.add(file);
        if (isOnline.value) void processRow(session, row);

        return row.id;
    }

    async function drain(session: UploadSession): Promise<void> {
        const { service, controller } = session;
        const { signal } = controller;
        if (!isOnline.value || signal.aborted) return;

        const rows = await service.list().catch((error: unknown) => {
            if (!signal.aborted) console.warn('Could not list scheduled uploads', error);
            return [];
        });

        for (const row of rows) {
            if (!isOnline.value || signal.aborted) break;
            await processRow(session, row);
        }
    }

    async function processRow(session: UploadSession, row: ScheduledUpload): Promise<void> {
        const { service, controller } = session;
        const { signal } = controller;
        if (signal.aborted) return;

        try {
            const result = await service.process(row, signal);
            if (result.status === 'uploaded_with_cleanup_error') {
                console.warn('Could not remove uploaded file', row.id, result.error);
            }
        } catch (error) {
            if (!signal.aborted) console.warn('Could not process upload', row.id, error);
        }
    }

    onScopeDispose(() => {
        if (activeSession) detach(activeSession);
    });

    return { attach, scheduleUpload };
});
