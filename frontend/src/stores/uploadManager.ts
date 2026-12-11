import { defineStore } from 'pinia';
import { onScopeDispose } from 'vue';
import { useOnlineConnection } from 'src/composables/useOnlineConnection';
import type { ScheduledUpload, UploaderService } from 'src/lib/uploaderService';

interface UploadSession {
    service: UploaderService;
    controller: AbortController;
    pending: Set<Promise<unknown>>;
}

export const useUploadManager = defineStore('uploadManager', () => {
    let activeSession: UploadSession | null = null;

    const { isOnline } = useOnlineConnection({ onOnline: startDrain });

    function attach(service: UploaderService): () => void {
        if (activeSession) detach(activeSession);

        const session: UploadSession = {
            service,
            controller: new AbortController(),
            pending: new Set(),
        };
        activeSession = session;
        startDrain();

        return () => detach(session);
    }

    function detach(session: UploadSession): void {
        if (activeSession === session) activeSession = null;
        session.controller.abort();
    }

    async function pause(): Promise<void> {
        const session = activeSession;
        if (!session) return;

        session.controller.abort();
        await Promise.allSettled(session.pending);
    }

    function resume(): void {
        const session = activeSession;
        if (!session || !session.controller.signal.aborted) return;

        session.controller = new AbortController();
        startDrain();
    }

    async function scheduleUpload(file: File): Promise<string> {
        const session = activeSession;
        if (!session) throw new Error('The upload session is unavailable.');

        const { signal } = session.controller;
        if (signal.aborted) throw new Error('Uploads are paused.');

        const row = await track(session, session.service.add(file));
        if (isOnline.value && !signal.aborted) {
            void track(session, processRow(session.service, row, signal));
        }

        return row.id;
    }

    function startDrain(): void {
        const session = activeSession;
        if (!session || !isOnline.value || session.controller.signal.aborted) return;

        void track(session, drain(session.service, session.controller.signal));
    }

    async function track<T>(session: UploadSession, work: Promise<T>): Promise<T> {
        session.pending.add(work);
        try {
            return await work;
        } finally {
            session.pending.delete(work);
        }
    }

    async function drain(service: UploaderService, signal: AbortSignal): Promise<void> {
        const rows = await service.list().catch((error: unknown) => {
            if (!signal.aborted) console.warn('Could not list scheduled uploads', error);
            return [];
        });

        for (const row of rows) {
            if (!isOnline.value || signal.aborted) break;
            await processRow(service, row, signal);
        }
    }

    async function processRow(
        service: UploaderService,
        row: ScheduledUpload,
        signal: AbortSignal,
    ): Promise<void> {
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

    return { attach, scheduleUpload, pause, resume };
});
