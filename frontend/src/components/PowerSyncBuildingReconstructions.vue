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
                :to="{ name: 'app-capture', query: { buildingId } }"
            />
        </div>

        <PowerSyncQueryState
            class="reconstructions-query"
            :is-loading="isLoading"
            :error="error"
            :loading-message="t('reconstructions.loading')"
            :error-message="t('reconstructions.loadFailed')"
        >
            <template #pending>
                <div class="q-px-md">
                    <q-skeleton v-for="index in 3" :key="index" height="72px" class="q-mb-sm" />
                </div>
            </template>
            <q-list v-if="reconstructions.length" separator class="reconstructions-list">
                <ReconstructionListRow
                    v-for="reconstruction in reconstructions"
                    :key="reconstruction.id"
                    :reconstruction="reconstruction"
                    :model-value="expandedId === reconstruction.id"
                    :links="{
                        processing: {
                            name: 'app-building-processing',
                            params: { id: buildingId, reconstructionId: reconstruction.id },
                        },
                        plan2d: {
                            name: 'app-building-plan-2d',
                            params: { id: buildingId, reconstructionId: reconstruction.id },
                        },
                        plan3d: {
                            name: 'app-building-plan-3d',
                            params: { id: buildingId, reconstructionId: reconstruction.id },
                        },
                    }"
                    :delete-disabled="isDeletePending"
                    @update:model-value="(open) => setExpanded(reconstruction.id, open)"
                    @request-delete="confirmDelete(reconstruction.id)"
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
                {{ t('reconstructions.empty') }}
            </p>
        </PowerSyncQueryState>

        <nav
            v-if="total > 0"
            :aria-label="t('reconstructions.pagination')"
            class="row justify-center q-pt-md"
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
import { useQuasar } from 'quasar';
import { computed, onScopeDispose, ref, watch } from 'vue';
import { useI18n } from 'vue-i18n';
import PowerSyncQueryState from 'src/components/PowerSyncQueryState.vue';
import ReconstructionListRow from 'src/components/ReconstructionListRow.vue';
import ReconstructionVideo from 'src/components/ReconstructionVideo.vue';
import { useDeleteSyncedReconstructionMutation } from 'src/mutations/syncedReconstructions';
import { useSyncedReconstructions } from 'src/queries/syncedReconstructions';

const props = defineProps<{ buildingId: string }>();
const { t } = useI18n();
const $q = useQuasar();
const { mutateAsync: deleteReconstruction, isLoading: isDeletePending } =
    useDeleteSyncedReconstructionMutation();
let active = true;

onScopeDispose(() => {
    active = false;
});

const page = ref(1);
const pageSize = 20;
const expandedId = ref<string | null>(null);
const {
    reconstructions,
    total,
    isLoading: isQueryLoading,
    error,
} = useSyncedReconstructions(() => ({
    buildingId: props.buildingId,
    limit: pageSize,
    offset: (page.value - 1) * pageSize,
}));
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / pageSize)));
const isLoading = computed(
    () => isQueryLoading.value || (total.value > 0 && reconstructions.value.length === 0),
);
function setExpanded(id: string, open: boolean) {
    if (open) expandedId.value = id;
    else if (expandedId.value === id) expandedId.value = null;
}

function confirmDelete(reconstructionId: string): void {
    const buildingId = props.buildingId;

    $q.dialog({
        title: t('reconstructions.deleteTitle'),
        message: t('reconstructions.named', { id: reconstructionId.slice(0, 8) }),
        cancel: t('reconstructions.deleteNo'),
        ok: t('reconstructions.deleteYes'),
        persistent: true,
    }).onOk(() => {
        void deleteCapture(buildingId, reconstructionId);
    });
}

async function deleteCapture(buildingId: string, reconstructionId: string): Promise<void> {
    if (!active || isDeletePending.value) return;

    try {
        await deleteReconstruction({ buildingId, reconstructionId });
    } catch {
        if (active) {
            $q.notify({
                type: 'negative',
                message: t('reconstructions.deleteFailed'),
                position: 'top',
            });
        }
    }
}

watch(pageCount, (count) => {
    page.value = Math.min(page.value, count);
});
watch(page, () => {
    expandedId.value = null;
});
watch(reconstructions, (rows) => {
    if (!rows.some((row) => row.id === expandedId.value)) expandedId.value = null;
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
