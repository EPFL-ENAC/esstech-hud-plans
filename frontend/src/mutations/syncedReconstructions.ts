import { useMutation } from '@pinia/colada';
import { usePowerSync } from '@powersync/vue';
import { ApiError } from 'src/lib/api';
import { getAuthSubject } from 'src/lib/auth';
import type { BuildingSelection, SplatGenerationSettings } from 'src/lib/buildings';
import {
    queueReconstructionCancellation,
    softDeleteReconstructionLocally,
} from 'src/lib/syncedReconstructionWrites';

export type SyncedReconstructionSubmission = BuildingSelection & {
    uploadId: string;
    settings: SplatGenerationSettings;
};

export interface ReconstructionDestination {
    buildingId: string;
    reconstructionId: string;
}

export function useSubmitSyncedReconstructionMutation() {
    const db = usePowerSync();
    const ownerId = getAuthSubject();

    return useMutation<ReconstructionDestination, SyncedReconstructionSubmission, unknown>({
        mutation(submission) {
            if (ownerId === null || getAuthSubject() !== ownerId) {
                throw new ApiError('Submission account has changed', 401, null);
            }

            const buildingId = submission.buildingId ?? crypto.randomUUID();
            const reconstructionId = crypto.randomUUID();
            const settings = JSON.stringify(submission.settings);
            const now = new Date().toISOString();

            return db.value.writeTransaction(async (tx) => {
                if (submission.buildingId === null) {
                    const { name, address, latitude, longitude } = submission.building;

                    await tx.execute(
                        `INSERT INTO buildings (
                            id, user_id, name, search_name, address, latitude, longitude,
                            created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)`,
                        [
                            buildingId,
                            ownerId,
                            name,
                            name.toLowerCase(),
                            address ?? null,
                            latitude,
                            longitude,
                            now,
                            now,
                        ],
                    );
                }

                await tx.execute(
                    `INSERT INTO reconstructions (
                        id, building_id, upload_id, status, progress, settings,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, 'queued', 0, ?, ?, ?)`,
                    [reconstructionId, buildingId, submission.uploadId, settings, now, now],
                );

                return { buildingId, reconstructionId };
            });
        },
    });
}

export function useCancelSyncedReconstructionMutation() {
    const db = usePowerSync();

    return useMutation<boolean, ReconstructionDestination, unknown>({
        mutation({ buildingId, reconstructionId }) {
            return queueReconstructionCancellation(db.value, buildingId, reconstructionId);
        },
    });
}

export function useDeleteSyncedReconstructionMutation() {
    const db = usePowerSync();

    return useMutation<void, ReconstructionDestination, unknown>({
        mutation({ buildingId, reconstructionId }) {
            return softDeleteReconstructionLocally(db.value, buildingId, reconstructionId);
        },
    });
}
