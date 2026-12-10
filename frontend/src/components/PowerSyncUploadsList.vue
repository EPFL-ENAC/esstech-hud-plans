<template>
    <section :aria-label="t('uploads.title')" class="q-pt-md">
        <power-sync-query-state
            class="uploads-query"
            :is-loading="isLoading"
            :error="error"
            :loading-message="t('uploads.loading')"
            :error-message="t('uploads.loadFailed')"
        >
            <template #pending>
                <div class="q-px-md">
                    <q-skeleton v-for="index in 3" :key="index" height="64px" class="q-mb-sm" />
                </div>
            </template>

            <q-list
                v-if="uploads.length"
                separator
                class="uploads-list"
                :role="getSelectedUploadRoute ? 'navigation' : 'list'"
                :aria-label="getSelectedUploadRoute ? t('uploads.title') : undefined"
            >
                <upload-list-row
                    v-for="upload in uploads"
                    :key="upload.id"
                    :upload="upload"
                    :to="getSelectedUploadRoute?.(upload.id)"
                />
            </q-list>
            <p v-else class="q-px-md text-grey-7" role="status">{{ t('uploads.empty') }}</p>
        </power-sync-query-state>

        <nav
            v-if="pageCount > 1"
            :aria-label="t('uploads.pagination')"
            class="row justify-center q-pa-md"
        >
            <q-pagination
                v-model="page"
                :max="pageCount"
                :max-pages="5"
                :boundary-numbers="false"
                :ellipses="false"
                direction-links
                color="primary"
                :disable="isLoading"
            />
        </nav>
    </section>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { useI18n } from 'vue-i18n';
import type { RouteLocationRaw } from 'vue-router';
import PowerSyncQueryState from 'src/components/PowerSyncQueryState.vue';
import UploadListRow from 'src/components/UploadListRow.vue';
import { useAllUploads } from 'src/queries/syncedUploads';

defineProps<{ getSelectedUploadRoute?: (uploadId: string) => RouteLocationRaw }>();

const { t } = useI18n();
const page = ref(1);
const pageSize = 20;
const {
    uploads,
    total,
    isLoading: isQueryLoading,
    error,
} = useAllUploads(() => ({
    limit: pageSize,
    offset: (page.value - 1) * pageSize,
}));
const pageCount = computed<number>((previous = 1) =>
    isQueryLoading.value || error.value ? previous : Math.max(1, Math.ceil(total.value / pageSize)),
);
const isLoading = computed(
    () => isQueryLoading.value || (total.value > 0 && uploads.value.length === 0),
);

watch(pageCount, (lastPage) => {
    page.value = Math.min(page.value, lastPage);
});
</script>

<style scoped>
.uploads-query :deep(.query-error) {
    margin-inline: 1rem;
}

.uploads-list {
    border-top: 1px solid rgba(0, 0, 0, 0.12);
    border-bottom: 1px solid rgba(0, 0, 0, 0.12);
}
</style>
