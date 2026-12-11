import { UpdateType, type CommonPowerSyncDatabase, type CrudEntry } from '@powersync/web';
import { ApiError, requestJson } from 'src/lib/api';
import { deleteReconstruction, type SplatGenerationSettings } from 'src/lib/buildings';
import type { UploadHandler, UploadResult } from 'src/lib/powerSyncUpload';

interface ReconstructionPutData {
    building_id: string;
    upload_id: string;
    settings: string;
}

export const uploadReconstructionPut: UploadHandler = async (entry, signal, rejections) => {
    const { building_id, upload_id, settings } = entry.opData as ReconstructionPutData;
    const rejectedBuilding = rejections.find(
        ({ entry: write }) =>
            write.table === 'buildings' && write.op === UpdateType.PUT && write.id === building_id,
    );
    if (rejectedBuilding) {
        return { status: 'rejected', messageKey: rejectedBuilding.messageKey };
    }

    try {
        await requestJson(
            `/buildings/${encodeURIComponent(building_id)}/reconstructions/${encodeURIComponent(entry.id)}`,
            {
                method: 'PUT',
                signal,
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    upload_id,
                    settings: JSON.parse(settings) as SplatGenerationSettings,
                }),
            },
        );
        return { status: 'applied' };
    } catch (error) {
        if (!(error instanceof ApiError) || ![404, 409, 422].includes(error.status)) throw error;

        return {
            status: 'rejected',
            messageKey:
                error.status === 422
                    ? 'reconstructions.errors.invalidSettings'
                    : 'reconstructions.errors.submitFailed',
        };
    }
};

export async function softDeleteReconstructionLocally(
    db: CommonPowerSyncDatabase,
    buildingId: string,
    reconstructionId: string,
): Promise<void> {
    const now = new Date().toISOString();
    await db.execute(
        `UPDATE reconstructions
         SET deleted_at = ?, updated_at = ?
         WHERE id = ? AND building_id = ? AND deleted_at IS NULL`,
        [now, now, reconstructionId, buildingId],
    );
}

export const uploadReconstructionPatch: UploadHandler = async (entry, signal) => {
    const data = entry.opData ?? {};
    if (
        typeof data.deleted_at === 'string' &&
        Object.keys(data).every((field) => field === 'deleted_at' || field === 'updated_at')
    ) {
        return uploadReconstructionDelete(entry, signal);
    }

    return { status: 'rejected', messageKey: 'powerSync.uploadFailed' };
};

async function uploadReconstructionDelete(
    entry: CrudEntry,
    signal: AbortSignal,
): Promise<UploadResult> {
    const buildingId: unknown = entry.previousValues?.building_id;
    const rejected = { status: 'rejected', messageKey: 'reconstructions.deleteFailed' } as const;

    if (typeof buildingId !== 'string') return rejected;

    try {
        await deleteReconstruction(buildingId, entry.id, signal);
        return { status: 'applied' };
    } catch (error) {
        if (error instanceof ApiError && error.status === 404) {
            return { status: 'applied' };
        }
        if (error instanceof ApiError && error.status === 422) {
            return rejected;
        }
        throw error;
    }
}
