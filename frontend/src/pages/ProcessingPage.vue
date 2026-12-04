<template>
    <q-page
        class="bg-white text-dark q-px-md"
        style="padding-top: 64px; display: flex; flex-direction: column; align-items: center"
    >
        <page-header :title="t('reconstructions.status.running')" />

        <reconstruction-progress :reconstruction="reconstruction">
            <template #status="{ percentage }">{{ statusLabel(percentage) }}</template>
            <template #actions="{ isFailureState }">
                <q-btn
                    v-if="!isFailureState && !isCompletedState"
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
    </q-page>
</template>

<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { useQuasar } from 'quasar';
import PageHeader from 'src/components/PageHeader.vue';
import ReconstructionProgress from 'src/components/ReconstructionProgress.vue';
import { isReconstructionProcessing } from 'src/lib/buildings';
import { useReconstructionsQuery, useReconstructionStepQuery } from 'src/queries/reconstructions';
import { useI18n } from 'vue-i18n';
import { useCancelReconstructionMutation } from 'src/mutations/reconstructions';

const { t } = useI18n();

const route = useRoute();
const router = useRouter();
const $q = useQuasar();

const buildingId = computed(() => route.params.id as string);
const requestedReconstructionId = computed(() => route.query.reconstruction as string | null);
const offset = ref(0);
const { data } = useReconstructionsQuery(buildingId, offset);
const { mutateAsync: cancelReconstruction, isLoading: isCancelPending } =
    useCancelReconstructionMutation();

// Same source as the status chips in the reconstruction list.
const reconstructions = computed(() => data.value?.items ?? []);
const reconstruction = computed(() => {
    const list = reconstructions.value;
    // Prefer the reconstruction the user opened the drawer for, then any
    // active one, then the most recent row.
    const requested = requestedReconstructionId.value
        ? list.find(({ id }) => id === requestedReconstructionId.value)
        : undefined;
    return requested ?? list.find((item) => isReconstructionProcessing(item.status)) ?? list[0];
});

const isCompletedState = computed(() => reconstruction.value?.status === 'completed');

// Redirect to the building page if the reconstruction is completed
let redirectTimer: ReturnType<typeof setTimeout> | null = null;
onUnmounted(() => {
    if (redirectTimer !== null) clearTimeout(redirectTimer);
});
watch(
    isCompletedState,
    (completed) => {
        if (!completed || redirectTimer !== null) return;
        redirectTimer = setTimeout(() => {
            redirectTimer = null;
            void router.replace(`/building/${buildingId.value}`);
        }, 1500);
    },
    { immediate: true },
);
const reconstructionId = computed(() => reconstruction.value?.id ?? '');
const { data: currentStep } = useReconstructionStepQuery(buildingId, reconstructionId);
const currentStepDisplay = computed(() => {
    const step = currentStep.value;
    if (!step) return null;
    const words = step.split('-').join(' ');
    return words.charAt(0).toUpperCase() + words.slice(1);
});
function statusLabel(percentage: number): string {
    const reconstructionValue = reconstruction.value;
    if (!reconstructionValue) {
        return t('reconstructions.noReconstruction');
    }
    if (reconstructionValue.status === 'running') {
        const step = currentStepDisplay.value;
        if (step) return step;
        return t('reconstructions.processingProgress', { progress: percentage });
    }
    return t(`reconstructions.status.${reconstructionValue.status}`);
}

function confirmCancel() {
    $q.dialog({
        title: t('processing.cancelTitle'),
        message: t('processing.cancelConfirmation', {
            name: t('reconstructions.named', {
                id: reconstruction.value?.id.slice(0, 8) ?? '',
            }),
        }),
        cancel: t('processing.cancelNo'),
        ok: t('processing.cancelYes'),
        persistent: true,
    }).onOk(() => {
        void confirmCancelProcessing();
    });
}

async function confirmCancelProcessing() {
    const reconstructionId = reconstruction.value?.id;
    if (!reconstructionId || isCancelPending.value) return;

    try {
        const result = await cancelReconstruction({
            buildingId: buildingId.value,
            reconstructionId,
        });
        $q.notify({
            type: 'positive',
            message: t(
                result.status === 'cancelling'
                    ? 'processing.cancelRequested'
                    : 'processing.cancelled',
            ),
            position: 'top',
        });
        void router.replace(`/building/${buildingId.value}`);
    } catch {
        $q.notify({
            type: 'negative',
            message: t('processing.cancelFailed'),
            position: 'top',
        });
    }
}
</script>
