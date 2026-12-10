import type { CommonPowerSyncDatabase, CrudEntry } from '@powersync/web';
import { requestJson } from 'src/lib/api';
import {
    ApiError,
    isValidBuildingCreate,
    updateBuilding,
    type BuildingCreate,
    type BuildingUpdate,
} from 'src/lib/buildings';
import type { UploadResult } from 'src/lib/powerSyncUpload';

export type BuildingDetails = Required<BuildingCreate>;

const editableFields = ['name', 'address', 'latitude', 'longitude'] as const;

type BuildingSaveResult =
    | { status: 'saved'; details: BuildingDetails }
    | { status: 'unavailable' | 'invalidDetails' };

export function toBuildingDetails(value: BuildingCreate): BuildingDetails {
    return {
        name: value.name,
        address: value.address ?? null,
        latitude: value.latitude,
        longitude: value.longitude,
    };
}

export function getBuildingChanges(
    baseline: BuildingDetails,
    draft: BuildingDetails,
): BuildingUpdate {
    return {
        ...(draft.name !== baseline.name && { name: draft.name }),
        ...(draft.address !== baseline.address && { address: draft.address }),
        ...(draft.latitude !== baseline.latitude && { latitude: draft.latitude }),
        ...(draft.longitude !== baseline.longitude && { longitude: draft.longitude }),
    };
}

export async function saveBuildingLocally(
    db: CommonPowerSyncDatabase,
    id: string,
    patch: BuildingUpdate,
): Promise<BuildingSaveResult> {
    return db.writeTransaction(async (tx) => {
        const current = await tx.getOptional<BuildingDetails>(
            `SELECT name, address, latitude, longitude
             FROM buildings WHERE id = ? AND deleted_at IS NULL`,
            [id],
        );
        if (!current) return { status: 'unavailable' };

        const details = { ...current, ...patch };
        if (!isValidBuildingCreate(details)) return { status: 'invalidDetails' };

        await tx.execute(
            `UPDATE buildings
             SET name = ?, address = ?, latitude = ?, longitude = ?, search_name = ?
             WHERE id = ?`,
            [
                details.name,
                details.address,
                details.latitude,
                details.longitude,
                details.name.toLowerCase(),
                id,
            ],
        );
        return { status: 'saved', details };
    });
}

export async function uploadBuildingPatch(
    entry: CrudEntry,
    signal: AbortSignal,
): Promise<UploadResult> {
    const data = entry.opData ?? {};
    const fields = editableFields.filter((field) => data[field] !== undefined);
    if (!fields.length) return { status: 'applied' };

    const patch = Object.fromEntries(fields.map((field) => [field, data[field]])) as BuildingUpdate;
    try {
        await updateBuilding(entry.id, patch, signal);
        return { status: 'applied' };
    } catch (error) {
        if (error instanceof ApiError && error.status === 404) {
            return { status: 'rejected', messageKey: 'buildings.errors.unavailable' };
        }
        if (error instanceof ApiError && error.status === 422) {
            return { status: 'rejected', messageKey: 'buildings.errors.invalidDetails' };
        }
        throw error;
    }
}

export async function uploadBuildingPut(
    entry: CrudEntry,
    signal: AbortSignal,
): Promise<UploadResult> {
    const { name, address, latitude, longitude } = entry.opData as BuildingCreate;

    try {
        await requestJson(`/buildings/${encodeURIComponent(entry.id)}`, {
            method: 'PUT',
            signal,
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ name, address, latitude, longitude }),
        });
        return { status: 'applied' };
    } catch (error) {
        if (error instanceof ApiError && [404, 409].includes(error.status)) {
            return { status: 'rejected', messageKey: 'buildings.errors.unavailable' };
        }
        if (error instanceof ApiError && error.status === 422) {
            return { status: 'rejected', messageKey: 'buildings.errors.invalidDetails' };
        }
        throw error;
    }
}
