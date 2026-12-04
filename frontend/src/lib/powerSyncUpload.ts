import type { CommonPowerSyncDatabase, CrudEntry, UpdateType } from '@powersync/web';

export type UploadResult = { status: 'applied' } | { status: 'rejected'; messageKey: string };

export type UploadHandler = (entry: CrudEntry, signal: AbortSignal) => Promise<UploadResult>;
export type UploadHandlers = ReadonlyMap<string, Partial<Record<UpdateType, UploadHandler>>>;

interface UploadSession {
    signal: AbortSignal;
    isCurrent: () => boolean;
    onRejected: (messageKey: string) => void;
}

export async function uploadNextTransaction(
    db: CommonPowerSyncDatabase,
    handlers: UploadHandlers,
    session: UploadSession,
): Promise<void> {
    if (!session.isCurrent()) return;

    const transaction = await db.getNextCrudTransaction();
    if (!transaction || !session.isCurrent()) return;

    const writes = transaction.crud.map((entry) => {
        const handler = handlers.get(entry.table)?.[entry.op];
        if (!handler) {
            throw new Error(`No PowerSync upload handler for ${entry.table} ${entry.op}`);
        }
        return { entry, handler };
    });

    const rejections: string[] = [];

    // A retry replays the transaction in order. Handlers must be safe to replay.
    for (const { entry, handler } of writes) {
        if (!session.isCurrent()) return;

        const result = await handler(entry, session.signal);
        if (result.status === 'rejected') rejections.push(result.messageKey);
    }

    if (!session.isCurrent()) return;
    await transaction.complete();

    for (const messageKey of rejections) {
        if (!session.isCurrent()) return;
        session.onRejected(messageKey);
    }
}
