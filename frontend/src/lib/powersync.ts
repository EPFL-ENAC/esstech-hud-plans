import {
    PowerSyncDatabase,
    Schema,
    Table,
    UpdateType,
    column,
    type CommonPowerSyncDatabase,
    type PowerSyncBackendConnector,
    type PowerSyncCredentials,
} from '@powersync/web';
import { requestJson } from 'src/lib/api';
import { getAuthSubject, isAuthenticated } from 'src/lib/auth';
import { uploadNextTransaction, type UploadHandlers } from 'src/lib/powerSyncUpload';
import { uploadBuildingPatch, uploadBuildingPut } from 'src/lib/syncedBuildingWrites';
import {
    uploadReconstructionPatch,
    uploadReconstructionPut,
} from 'src/lib/syncedReconstructionWrites';

const schema = new Schema({
    buildings: new Table(
        {
            user_id: column.text,
            name: column.text,
            search_name: column.text,
            address: column.text,
            latitude: column.real,
            longitude: column.real,
            created_at: column.text,
            updated_at: column.text,
            deleted_at: column.text,
        },
        { ignoreEmptyUpdates: true },
    ),
    reconstructions: new Table(
        {
            building_id: column.text,
            upload_id: column.text,
            prefect_workflow_id: column.text,
            status: column.text,
            progress: column.real,
            current_step: column.text,
            error_message: column.text,
            settings: column.text,
            workspace_directory: column.text,
            input_video_path: column.text,
            raw_frames_directory: column.text,
            frames_directory: column.text,
            colmap_directory: column.text,
            splat_path: column.text,
            created_at: column.text,
            updated_at: column.text,
            deleted_at: column.text,
        },
        {
            indexes: { latest_by_building: ['building_id', '-created_at'] },
            trackPrevious: { columns: ['building_id'], onlyWhenChanged: false },
        },
    ),
    user_uploads: new Table({
        user_id: column.text,
        name: column.text,
        description: column.text,
        filename: column.text,
        size_bytes: column.integer,
        uploaded_bytes: column.integer,
        status: column.text,
        created_at: column.text,
        uploaded_at: column.text,
    }),
    scheduled_uploads: Table.createLocalOnly({
        file_id: column.text,
        filename: column.text,
        size_bytes: column.integer,
        created_at: column.text,
    }),
});

const uploadHandlers: UploadHandlers = new Map([
    [
        'buildings',
        {
            [UpdateType.PUT]: uploadBuildingPut,
            [UpdateType.PATCH]: uploadBuildingPatch,
        },
    ],
    [
        'reconstructions',
        {
            [UpdateType.PUT]: uploadReconstructionPut,
            [UpdateType.PATCH]: uploadReconstructionPatch,
        },
    ],
]);

export class Connector implements PowerSyncBackendConnector {
    constructor(
        private readonly ownerId: string,
        private readonly signal: AbortSignal,
        private readonly onUploadRejected: (messageKey: string) => void,
    ) {}

    async fetchCredentials(): Promise<PowerSyncCredentials | null> {
        if (!this.isCurrentSession()) return null;

        const { token } = await requestJson<{ token: string }>('/auth/powersync/token', {
            method: 'POST',
            cache: 'no-store',
            signal: this.signal,
        });

        if (!this.isCurrentSession()) return null;

        return {
            endpoint: `${window.location.origin}/powersync`,
            token,
        };
    }

    async uploadData(database: CommonPowerSyncDatabase): Promise<void> {
        await uploadNextTransaction(database, uploadHandlers, {
            signal: this.signal,
            isCurrent: () => this.isCurrentSession(),
            onRejected: this.onUploadRejected,
        });
    }

    private isCurrentSession(): boolean {
        return !this.signal.aborted && isAuthenticated() && getAuthSubject() === this.ownerId;
    }
}

export function openPowerSync(ownerId: string): PowerSyncDatabase {
    return new PowerSyncDatabase({
        schema,
        database: {
            dbFilename: `hud-powersync-${ownerId}.sqlite`,
            enableMultiTabs: false,
        },
    });
}
