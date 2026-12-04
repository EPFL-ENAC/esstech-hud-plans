<template>
    <div class="q-gutter-y-md">
        <q-select
            v-model="selectedOption"
            outlined
            :options="options"
            :loading="isLoading"
            :disable="disable"
            :error="!resolvedOption"
            :error-message="
                t(
                    isLoading && !loadError
                        ? 'buildings.picker.loadingSelected'
                        : 'buildings.picker.unavailable',
                )
            "
            :label="t('buildings.title')"
        >
            <template #option="scope">
                <q-item v-bind="scope.itemProps">
                    <q-item-section>
                        <q-item-label>{{ scope.opt.label }}</q-item-label>
                    </q-item-section>
                </q-item>
                <q-separator
                    v-if="scope.index === 0 && options.length > 1"
                    class="q-virtual-scroll--with-prev"
                />
            </template>
        </q-select>

        <q-banner v-if="loadError" class="bg-red-1 text-negative" role="alert">
            {{ t('buildings.list.loadFailed') }}
        </q-banner>

        <building-details-editor
            v-if="selection.buildingId === null"
            v-model="newBuilding"
            :disable="disable"
        />
    </div>
</template>

<script setup lang="ts">
import { useStatus } from '@powersync/vue';
import { computed, ref, watch } from 'vue';
import { useI18n } from 'vue-i18n';
import BuildingDetailsEditor from 'src/components/BuildingDetailsEditor.vue';
import {
    isValidBuildingCreate,
    type BuildingCreate,
    type BuildingSelection,
} from 'src/lib/buildings';
import { useSyncedBuildingOptions } from 'src/queries/syncedBuildings';

interface SelectOption {
    label: string;
    value: string | null;
}

withDefaults(defineProps<{ disable?: boolean }>(), { disable: false });
const selection = defineModel<BuildingSelection>({ required: true });
const emit = defineEmits<{ valid: [value: boolean] }>();

const { t } = useI18n();
const syncStatus = useStatus();
const { data: buildings, isLoading, error: queryError } = useSyncedBuildingOptions();
const loadError = computed(
    () => queryError.value ?? (isLoading.value ? syncStatus.value.downloadError : undefined),
);

const options = computed<SelectOption[]>(() => [
    { label: t('buildings.picker.createNew'), value: null },
    ...buildings.value.map((building) => ({
        label: building.name.trim() || t('buildings.untitled'),
        value: building.id,
    })),
]);
const resolvedOption = computed(() =>
    options.value.find(({ value }) => value === selection.value.buildingId),
);

const draft = ref<BuildingCreate>({ name: '', latitude: null, longitude: null });
watch(
    selection,
    (value) => {
        if (value.buildingId === null) draft.value = value.building;
    },
    { immediate: true, flush: 'sync' },
);

const newBuilding = computed({
    get: () => (selection.value.buildingId === null ? selection.value.building : draft.value),
    set: (building: BuildingCreate) => {
        selection.value = { buildingId: null, building };
    },
});
const selectedOption = computed<SelectOption>({
    get: () =>
        resolvedOption.value ?? {
            label: t('buildings.picker.select'),
            value: selection.value.buildingId,
        },
    set: ({ value }) => {
        selection.value =
            value === null ? { buildingId: null, building: draft.value } : { buildingId: value };
    },
});

const isValid = computed(() =>
    selection.value.buildingId === null
        ? isValidBuildingCreate(selection.value.building)
        : resolvedOption.value !== undefined,
);
watch(isValid, (value) => emit('valid', value), { immediate: true, flush: 'sync' });
</script>
