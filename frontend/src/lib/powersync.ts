import {
    PowerSyncDatabase,
    Schema,
    type CommonPowerSyncDatabase,
    type PowerSyncBackendConnector,
    type PowerSyncCredentials,
} from '@powersync/web';
import { requestJson } from 'src/lib/api';
import { getAuthSubject, isAuthenticated } from 'src/lib/auth';

const schema = new Schema({});

export class Connector implements PowerSyncBackendConnector {
    constructor(
        private readonly ownerId: string,
        private readonly signal: AbortSignal,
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
        const transaction = await database.getNextCrudTransaction();
        if (!transaction) return;

        throw new Error('PowerSync uploads are not configured');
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
