<template>
    <q-page class="q-pa-md">
        <section class="sync-status q-mx-auto" aria-labelledby="power-sync-title">
            <h1 id="power-sync-title" class="text-h5 q-mt-none q-mb-md">
                {{ t('powerSync.title') }}
            </h1>

            <dl class="sync-status-details q-ma-none" aria-live="polite">
                <dt>{{ t('powerSync.connection') }}</dt>
                <dd>{{ t(connection) }}</dd>

                <dt>{{ t('powerSync.initialSync') }}</dt>
                <dd>{{ t(status.hasSynced ? 'powerSync.complete' : 'powerSync.pending') }}</dd>

                <dt>{{ t('powerSync.lastSynced') }}</dt>
                <dd>
                    {{ status.lastSyncedAt?.toLocaleString(locale) ?? t('powerSync.neverSynced') }}
                </dd>
            </dl>

            <p v-if="status.downloading" class="q-mt-md" role="status">
                {{ t('powerSync.downloading') }}
            </p>
            <p v-if="status.uploading" class="q-mt-md" role="status">
                {{ t('powerSync.uploading') }}
            </p>
            <p v-if="status.downloadError" class="q-mt-md text-negative" role="alert">
                {{ t('powerSync.connectionFailed') }}
            </p>
            <p v-if="status.uploadError" class="q-mt-md text-negative" role="alert">
                {{ t('powerSync.uploadFailed') }}
            </p>
        </section>
    </q-page>
</template>

<script setup lang="ts">
import { useStatus } from '@powersync/vue';
import { computed } from 'vue';
import { useI18n } from 'vue-i18n';

const status = useStatus();
const { t, locale } = useI18n();

const connection = computed(() => {
    if (status.value.connected) return 'powerSync.connected';
    if (status.value.connecting) return 'powerSync.connecting';
    return 'powerSync.disconnected';
});
</script>

<style scoped>
.sync-status {
    max-width: 36rem;
}

.sync-status-details {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 8px 16px;
}

.sync-status-details dt {
    font-weight: 500;
}

.sync-status-details dd {
    margin: 0;
}
</style>
