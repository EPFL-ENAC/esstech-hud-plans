<template>
    <section :aria-label="t('uploads.title')" class="q-pt-md">
        <QueryStateSwitcher
            class="uploads-query"
            :state="state"
            :async-status="isLoading ? 'loading' : 'idle'"
            :retry="refetch"
            :loading-message="t('uploads.loading')"
            :error-message="data ? t('uploads.refreshFailed') : t('uploads.loadFailed')"
        >
            <template #pending>
                <q-list separator class="uploads-list">
                    <q-item v-for="index in 3" :key="index" class="q-py-md" aria-hidden="true">
                        <q-item-section avatar>
                            <q-skeleton type="QAvatar" />
                        </q-item-section>
                        <q-item-section>
                            <q-skeleton type="text" width="60%" />
                            <q-skeleton type="text" width="40%" />
                        </q-item-section>
                    </q-item>
                </q-list>
            </template>
            <template #refreshing>
                <div class="q-px-md text-grey-7">
                    <q-spinner color="primary" class="q-mr-sm" />
                    {{ t('uploads.refreshing') }}
                </div>
            </template>
            <template #success>
                <q-list v-if="uploads.length" separator class="uploads-list" role="list">
                    <upload-list-row
                        v-for="upload in uploads"
                        :key="upload.id"
                        :upload="upload"
                        :clickable="canActivate(upload)"
                        @click="activateUpload(upload)"
                    >
                        <template v-if="$slots.action" #action>
                            <slot name="action" :upload="upload" />
                        </template>
                    </upload-list-row>
                </q-list>
                <p v-else class="q-px-md text-grey-7" role="status">
                    {{ offset > 0 ? t('uploads.emptyPage') : t('uploads.empty') }}
                </p>
            </template>
        </QueryStateSwitcher>

        <ListPaginator
            v-model:offset="offset"
            :query="query"
            :page-size="MY_UPLOADS_PAGE_SIZE"
            :disabled="isLoading"
            :ariaLabel="t('uploads.pagination')"
            class="q-pa-md"
        />
    </section>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue';
import { useI18n } from 'vue-i18n';
import QueryStateSwitcher from 'src/components/QueryStateSwitcher.vue';
import ListPaginator from 'src/components/ListPaginator.vue';
import UploadListRow from 'src/components/UploadListRow.vue';
import type { UserUpload } from 'src/lib/uploads';
import { MY_UPLOADS_PAGE_SIZE, useMyUploadsQuery } from 'src/queries/uploads';

defineSlots<{
    action?(props: { upload: UserUpload }): unknown;
}>();

const props = defineProps<{
    activate?: (upload: UserUpload) => void;
}>();
const { t } = useI18n();
const offset = ref(0);
const query = useMyUploadsQuery(offset);
const { data, state, refetch, isForegroundLoading: isLoading } = query;
const uploads = computed(() => data.value?.items ?? []);

function canActivate(upload: UserUpload): boolean {
    return props.activate !== undefined && upload.status !== 'failed';
}

function activateUpload(upload: UserUpload): void {
    if (canActivate(upload)) props.activate?.(upload);
}

defineExpose({ refetch, isLoading });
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
