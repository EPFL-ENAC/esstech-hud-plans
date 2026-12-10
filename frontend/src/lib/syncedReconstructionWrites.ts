import { UpdateType } from '@powersync/web';
import { ApiError, requestJson } from 'src/lib/api';
import type { SplatGenerationSettings } from 'src/lib/buildings';
import type { UploadHandler } from 'src/lib/powerSyncUpload';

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
