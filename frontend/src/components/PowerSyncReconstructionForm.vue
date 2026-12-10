<template>
    <div class="reconstruction-form">
        <section class="q-mb-xl">
            <h2 class="text-h6 text-weight-bold">{{ t('capture.destinationBuilding') }}</h2>
            <power-sync-building-picker v-model="buildingSelection" />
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
    </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { useI18n } from 'vue-i18n';
import PowerSyncBuildingPicker from 'src/components/PowerSyncBuildingPicker.vue';
import ReconstructionSettings from 'src/components/ReconstructionSettings.vue';
import type { BuildingSelection } from 'src/lib/buildings';
import {
    isValidReconstructionSettings,
    makeDefaultReconstructionSettings,
    type ReconstructionPreset,
} from 'src/lib/reconstruction-settings';

const props = defineProps<{ initialBuildingId: string | null }>();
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
</script>
