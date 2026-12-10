<template>
    <div class="reconstruction-form">
        <section class="q-mb-xl">
            <h2 class="text-h6 text-weight-bold">{{ t('capture.destinationBuilding') }}</h2>
            <power-sync-building-picker
                v-model="buildingSelection"
                :disable="isLoading || !!saved"
                @valid="hasValidBuilding = $event"
            />
        </section>

        <section>
            <h2 class="text-h6 text-weight-bold">{{ t('capture.reconstructionSettings') }}</h2>
            <q-select
                v-model="preset"
                outlined
                :options="presetOptions"
                emit-value
                map-options
                :label="t('capture.preset')"
                :disable="isLoading || !!saved"
            />
            <section
                v-if="preset === 'advanced'"
                class="q-mt-md"
                :aria-label="t('capture.advancedSettings')"
            >
                <reconstruction-settings v-model="advancedSettings" />
                <p v-if="!hasValidSettings" class="text-negative q-mt-md" role="alert">
                    {{ t('capture.invalidSettings') }}
                </p>
            </section>
        </section>

        <p v-if="uploadStatus === 'failed'" class="text-negative q-mt-md" role="alert">
            {{ t('reconstructions.fromUpload.failedUpload') }}
        </p>
        <q-banner v-if="errorMessage" class="bg-red-1 text-negative q-mt-md" role="alert">
            {{ errorMessage }}
        </q-banner>

        <q-btn
            v-if="saved"
            :to="processingRoute(saved)"
            :label="t('processing.details')"
            color="primary"
            class="full-width q-mt-lg"
            unelevated
            no-caps
            replace
        />
        <q-btn
            v-else
            :label="t('capture.startProcessing')"
            color="primary"
            class="full-width q-mt-lg"
            unelevated
            no-caps
            :loading="isLoading"
            :disable="!canSubmit"
            @click="startProcessing"
        />
    </div>
</template>

<script setup lang="ts">
import { computed, onScopeDispose, ref, watch } from 'vue';
import { useI18n } from 'vue-i18n';
import { useRouter, type RouteLocationRaw } from 'vue-router';
import PowerSyncBuildingPicker from 'src/components/PowerSyncBuildingPicker.vue';
import ReconstructionSettings from 'src/components/ReconstructionSettings.vue';
import { ApiError } from 'src/lib/api';
import type { BuildingSelection } from 'src/lib/buildings';
import {
    isValidReconstructionSettings,
    makeDefaultReconstructionSettings,
    toSplatGenerationSettings,
    type ReconstructionPreset,
} from 'src/lib/reconstruction-settings';
import {
    useSubmitSyncedReconstructionMutation,
    type ReconstructionDestination,
} from 'src/mutations/syncedReconstructions';
import type { UploadListEntry } from 'src/queries/syncedUploads';

const props = defineProps<{
    initialBuildingId: string | null;
    uploadId: string;
    uploadStatus: UploadListEntry['status'] | null;
}>();
const { t } = useI18n();

function defaultBuildingSelection(buildingId: string | null): BuildingSelection {
    if (buildingId !== null) return { buildingId };

    return {
        buildingId: null,
        building: {
            name: t('buildings.defaultName', { number: 1 }),
            latitude: null,
            longitude: null,
        },
    };
}

const buildingSelection = ref(defaultBuildingSelection(props.initialBuildingId));
watch(
    () => props.initialBuildingId,
    (buildingId) => {
        buildingSelection.value = defaultBuildingSelection(buildingId);
    },
);

const preset = ref<ReconstructionPreset>('indoors');
const presetOptions = computed(() => [
    { value: 'indoors', label: t('capture.presets.indoors') },
    { value: 'outdoors', label: t('capture.presets.outdoors') },
    { value: 'advanced', label: t('capture.presets.advanced') },
]);
const advancedSettings = ref(makeDefaultReconstructionSettings('advanced'));
const hasValidSettings = computed(() => isValidReconstructionSettings(advancedSettings.value));

const router = useRouter();
const hasValidBuilding = ref(false);
const { mutateAsync, data: saved, isLoading, error } = useSubmitSyncedReconstructionMutation();

const canSubmit = computed(
    () =>
        !isLoading.value &&
        !saved.value &&
        props.uploadStatus !== null &&
        props.uploadStatus !== 'failed' &&
        hasValidBuilding.value &&
        (preset.value !== 'advanced' || hasValidSettings.value),
);

const errorMessage = computed(() => {
    const failure = error.value;
    if (failure === null) return '';

    return t(
        failure instanceof ApiError && failure.status === 401
            ? 'reconstructions.errors.sessionExpired'
            : 'reconstructions.errors.submitFailed',
    );
});

let active = true;
onScopeDispose(() => {
    active = false;
});

function processingRoute({
    buildingId,
    reconstructionId,
}: ReconstructionDestination): RouteLocationRaw {
    return {
        name: 'app-building-processing',
        params: { id: buildingId, reconstructionId },
    };
}

async function startProcessing(): Promise<void> {
    if (!canSubmit.value) return;

    const config =
        preset.value === 'advanced'
            ? advancedSettings.value
            : makeDefaultReconstructionSettings(preset.value);
    const destination = await mutateAsync({
        ...buildingSelection.value,
        uploadId: props.uploadId,
        settings: toSplatGenerationSettings(config),
    }).catch(() => undefined);

    if (!active || !destination) return;
    await router.replace(processingRoute(destination)).catch(() => undefined);
}
</script>
