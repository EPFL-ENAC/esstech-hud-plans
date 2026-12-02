<template>
    <section aria-labelledby="reconstructions-title" class="q-mb-lg">
        <h2 id="reconstructions-title" class="q-px-md text-h6 text-weight-bold q-mb-md">
            {{ t('reconstructions.title') }}
        </h2>
        <div class="q-px-md q-mb-md">
            <q-btn
                :label="t('reconstructions.new')"
                icon="add"
                color="primary"
                class="full-width"
                unelevated
                no-caps
                :to="{ name: 'reconstruction-upload-picker', query: { buildingId } }"
            />
        </div>

        <QueryStateSwitcher
            class="reconstructions-query"
            :state="state"
            :async-status="isLoading ? 'loading' : 'idle'"
            :retry="refetch"
            :loading-message="t('reconstructions.loading')"
            :error-message="
                data ? t('reconstructions.refreshFailed') : t('reconstructions.loadFailed')
            "
        >
            <template #pending>
                <div class="q-px-md">
                    <q-skeleton v-for="index in 3" :key="index" height="72px" class="q-mb-sm" />
                </div>
            </template>
            <template #refreshing>
                <div class="q-px-md text-grey-7">
                    <q-spinner color="primary" class="q-mr-sm" />
                    {{ t('reconstructions.refreshing') }}
                </div>
            </template>
            <template #success>
                <q-list v-if="reconstructions.length" separator class="reconstructions-list">
                    <ReconstructionListRow
                        v-for="reconstruction in reconstructions"
                        :key="reconstruction.id"
                        :reconstruction="reconstruction"
                        :model-value="expandedId === reconstruction.id"
                        :links="{
                            processing: `/capture/processing/${buildingId}?reconstruction=${reconstruction.id}`,
                            plan2d: `/building/${buildingId}/plan/2d?reconstruction=${reconstruction.id}`,
                            plan3d: {
                                name: 'reconstruction-3d-plan',
                                params: { buildingId, reconstructionId: reconstruction.id },
                            },
                        }"
                        :delete-disabled="isDeleting"
                        @update:model-value="(open) => setExpanded(reconstruction.id, open)"
                        @request-delete="confirmDelete(reconstruction)"
                    >
                        <template #video="{ active }">
                            <reconstruction-video
                                :building-id="buildingId"
                                :reconstruction-id="reconstruction.id"
                                :active="active"
                            />
                        </template>
                    </ReconstructionListRow>
                </q-list>
                <p v-else class="q-px-md text-grey-7" role="status">
                    {{ offset === 0 ? t('reconstructions.empty') : t('reconstructions.emptyPage') }}
                </p>
            </template>
        </QueryStateSwitcher>
        <ListPaginator
            v-model:offset="offset"
            :query="query"
            :page-size="RECONSTRUCTIONS_PAGE_SIZE"
            :disabled="isLoading"
            :ariaLabel="t('reconstructions.pagination')"
            class="q-pt-md"
        />
    </section>
</template>

<script setup lang="ts">
import QueryStateSwitcher from 'src/components/QueryStateSwitcher.vue';
import ListPaginator from 'src/components/ListPaginator.vue';
import { computed, ref, toRef, watch } from 'vue';
import { useQuasar } from 'quasar';
import ReconstructionListRow from 'src/components/ReconstructionListRow.vue';
import ReconstructionVideo from 'src/components/ReconstructionVideo.vue';
import { deleteReconstruction, type Reconstruction } from 'src/lib/buildings';
import { RECONSTRUCTIONS_PAGE_SIZE, useReconstructionsQuery } from 'src/queries/reconstructions';
import { useI18n } from 'vue-i18n';

const { t } = useI18n();
const $q = useQuasar();

const props = defineProps<{ buildingId: string }>();
const offset = ref(0);
const expandedId = ref<string | null>(null);
watch(offset, () => {
    expandedId.value = null;
});
const query = useReconstructionsQuery(toRef(props, 'buildingId'), offset);
const { data, state, refetch, isForegroundLoading: isLoading } = query;
const reconstructions = computed(() => data.value?.items ?? []);
function setExpanded(id: string, open: boolean) {
    if (open) expandedId.value = id;
    else if (expandedId.value === id) expandedId.value = null;
}
const deletingId = ref<string | null>(null);
const isDeleting = computed(() => deletingId.value !== null);

function confirmDelete(reconstruction: Reconstruction) {
    $q.dialog({
        title: t('reconstructions.deleteTitle'),
        message: t('reconstructions.deleteConfirmation', {
            name: t('reconstructions.named', {
                id: reconstruction.id.slice(0, 8),
            }),
        }),
        cancel: t('reconstructions.deleteNo'),
        ok: t('reconstructions.deleteYes'),
        persistent: true,
    }).onOk(() => {
        void deleteCapture(reconstruction);
    });
}

async function deleteCapture(reconstruction: Reconstruction) {
    if (deletingId.value) return;

    deletingId.value = reconstruction.id;
    try {
        await deleteReconstruction(props.buildingId, reconstruction.id);
        $q.notify({
            type: 'positive',
            message: t('reconstructions.deleted'),
            position: 'top',
        });
        expandedId.value = null;
        void refetch();
    } catch {
        $q.notify({
            type: 'negative',
            message: t('reconstructions.deleteFailed'),
            position: 'top',
        });
    } finally {
        deletingId.value = null;
    }
}
watch(reconstructions, (rows) => {
    if (!rows.some(({ id }) => id === expandedId.value)) expandedId.value = null;
});
</script>

<style scoped>
.reconstructions-query :deep(.query-error) {
    margin-inline: 1rem;
}

.reconstructions-list {
    border-top: 1px solid rgba(0, 0, 0, 0.12);
    border-bottom: 1px solid rgba(0, 0, 0, 0.12);
}
</style>
