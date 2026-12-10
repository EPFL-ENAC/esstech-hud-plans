<template>
    <q-page class="bg-white text-dark q-px-md q-pb-xl" style="padding-top: 64px">
        <page-header :title="t('reconstructions.new')" :back-fallback="pickerRoute" />

        <power-sync-query-state
            class="q-mt-md"
            :is-loading="isLoading"
            :error="error"
            :loading-message="t('uploads.loading')"
            :error-message="t('reconstructions.fromUpload.loadFailed')"
        >
            <template #pending>
                <q-skeleton height="72px" />
            </template>

            <q-list v-if="upload" bordered class="rounded-borders" aria-live="polite">
                <upload-list-row :upload="upload" />
            </q-list>
            <p v-else class="text-grey-7 q-mb-none" role="status">
                {{ t('reconstructions.fromUpload.unavailable') }}
            </p>
        </power-sync-query-state>

        <power-sync-reconstruction-form
            v-if="formUploadId"
            :key="formUploadId"
            :initial-building-id="buildingId"
            :upload-id="formUploadId"
            :upload-status="upload?.status ?? null"
            class="q-mt-lg"
        />
    </q-page>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import { useI18n } from 'vue-i18n';
import { useRoute, type RouteLocationRaw } from 'vue-router';
import PageHeader from 'src/components/PageHeader.vue';
import PowerSyncQueryState from 'src/components/PowerSyncQueryState.vue';
import PowerSyncReconstructionForm from 'src/components/PowerSyncReconstructionForm.vue';
import UploadListRow from 'src/components/UploadListRow.vue';
import { useUpload } from 'src/queries/syncedUploads';

const props = defineProps<{ uploadId: string }>();
const { t } = useI18n();
const route = useRoute();

const { upload, isLoading, error } = useUpload(() => props.uploadId);
const buildingId = computed(() => {
    const value = route.query.buildingId;
    return typeof value === 'string' && value !== '' ? value : null;
});

// The queue row can disappear before its synced row arrives.
const formUploadId = computed<string | undefined>((previousId) => {
    const uploadId = props.uploadId;
    return upload.value?.id === uploadId || previousId === uploadId ? uploadId : undefined;
});

const pickerRoute = computed<RouteLocationRaw>(() => ({
    name: 'app-capture',
    query: { buildingId: route.query.buildingId },
}));
</script>
