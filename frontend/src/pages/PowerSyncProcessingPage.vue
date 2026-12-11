<template>
    <q-page class="bg-white text-dark q-px-md q-pb-xl" style="padding-top: 64px">
        <page-header :title="t('processing.details')" :back-fallback="{ name: 'app-library' }" />

        <power-sync-query-state
            :is-loading="isLoading"
            :error="error"
            :loading-message="t('reconstructions.loading')"
            :error-message="t('reconstructions.loadFailed')"
        >
            <template #pending>
                <div class="column items-center q-mt-lg">
                    <q-skeleton type="circle" size="140px" />
                </div>
            </template>

            <q-banner
                v-if="status === 'queued'"
                rounded
                class="bg-secondary text-primary"
                role="status"
            >
                {{ t('reconstructions.queued') }}
            </q-banner>
            <reconstruction-progress v-else-if="reconstruction" :reconstruction="reconstruction">
                <template #status="{ percentage }">{{ statusLabel(percentage) }}</template>
                <template #actions>
                    <q-btn
                        v-if="canCancel"
                        :label="t('processing.cancelButton')"
                        outline
                        color="negative"
                        class="full-width q-mb-md"
                        unelevated
                        no-caps
                        :disable="isCancelPending"
                        @click="confirmCancel"
                    />
                </template>
            </reconstruction-progress>
            <p v-else class="q-mt-md text-grey-7" role="status">
                {{ t('reconstructions.noReconstruction') }}
            </p>
        </power-sync-query-state>
    </q-page>
</template>

<script setup lang="ts">
import { useStatus } from '@powersync/vue';
import { useQuasar } from 'quasar';
import { computed, onScopeDispose, watch } from 'vue';
import { useI18n } from 'vue-i18n';
import { useRouter } from 'vue-router';
import PageHeader from 'src/components/PageHeader.vue';
import PowerSyncQueryState from 'src/components/PowerSyncQueryState.vue';
import ReconstructionProgress from 'src/components/ReconstructionProgress.vue';
import { canCancelSyncedReconstruction } from 'src/lib/syncedReconstructionWrites';
import { useCancelSyncedReconstructionMutation } from 'src/mutations/syncedReconstructions';
import { useSyncedReconstruction } from 'src/queries/syncedReconstructions';

const props = defineProps<{ buildingId: string; reconstructionId: string }>();
const { t } = useI18n();
const $q = useQuasar();
const router = useRouter();
const syncStatus = useStatus();
const {
    reconstruction,
    isLoading,
    error: queryError,
} = useSyncedReconstruction(
    () => props.buildingId,
    () => props.reconstructionId,
);
const error = computed(
    () => queryError.value ?? (isLoading.value ? syncStatus.value.downloadError : undefined),
);

const status = computed(() => reconstruction.value?.status);
const canCancel = computed(() => canCancelSyncedReconstruction(status.value));
const { mutateAsync: queueCancellation, isLoading: isCancelPending } =
    useCancelSyncedReconstructionMutation();

function statusLabel(percentage: number): string {
    const currentStatus = status.value;
    if (currentStatus === 'running') {
        if (reconstruction.value?.current_step) {
            return t(`reconstructions.steps.${reconstruction.value?.current_step}`);
        }
        return t('reconstructions.processingProgress', { progress: percentage });
    }
    return currentStatus ? t(`reconstructions.status.${currentStatus}`) : '';
}

let active = true;
onScopeDispose(() => {
    active = false;
});

function openBuilding() {
    void router.replace({ name: 'app-building', params: { id: props.buildingId } });
}

watch(
    status,
    (value, _, onCleanup) => {
        if (value !== 'completed') return;
        const timer = setTimeout(openBuilding, 1500);
        onCleanup(() => clearTimeout(timer));
    },
    { immediate: true },
);

function confirmCancel() {
    $q.dialog({
        title: t('processing.cancelTitle'),
        message: t('processing.cancelConfirmation', {
            name: t('reconstructions.named', { id: props.reconstructionId.slice(0, 8) }),
        }),
        cancel: t('processing.cancelNo'),
        ok: t('processing.cancelYes'),
        persistent: true,
    }).onOk(() => {
        void requestCancellation();
    });
}

async function requestCancellation() {
    if (!active || !canCancel.value || isCancelPending.value) return;

    try {
        const queued = await queueCancellation({
            buildingId: props.buildingId,
            reconstructionId: props.reconstructionId,
        });
        if (!active || !queued) return;

        $q.notify({
            type: 'positive',
            message: t('processing.cancelQueued'),
            position: 'top',
        });
        openBuilding();
    } catch {
        if (active) {
            $q.notify({
                type: 'negative',
                message: t('processing.cancelFailed'),
                position: 'top',
            });
        }
    }
}
</script>
