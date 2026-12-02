<template>
    <q-page class="bg-white text-dark q-px-md q-pb-xl" style="padding-top: 64px">
        <page-header :title="t('buildings.dataTitle', { name: buildingName })" />

        <PowerSyncQueryState
            :is-loading="isLoading"
            :error="error"
            :loading-message="t('buildings.loading')"
            :error-message="t('buildings.loadFailed')"
        >
            <template #pending>
                <div aria-hidden="true">
                    <q-skeleton type="text" width="60%" class="q-mb-md" />
                    <q-skeleton height="56px" class="q-mb-md" />
                    <q-skeleton height="200px" square />
                </div>
            </template>

            <q-form v-if="draft" class="q-mb-lg" @submit.prevent>
                <h2 class="text-h6 text-weight-bold q-mb-md">
                    {{ t('buildings.localization') }}
                </h2>
                <building-details-editor v-model="draft" />
                <q-btn
                    type="submit"
                    :label="t('common.save')"
                    color="primary"
                    class="full-width q-mt-md"
                    unelevated
                    no-caps
                    disable
                />
            </q-form>
            <p v-else class="text-negative" role="alert">
                {{ t('buildings.notFound') }}
            </p>
        </PowerSyncQueryState>

        <section class="q-mb-lg" aria-disabled="true">
            <h2 class="text-h6 text-weight-bold q-mb-md">
                {{ t('buildings.classification') }}
            </h2>
            <q-select
                v-model="buildingType"
                outlined
                :options="buildingTypeOptions"
                emit-value
                map-options
                :label="t('buildings.buildingType')"
                class="q-mb-md"
                disable
            />

            <div class="row wrap q-gutter-sm q-mb-md">
                <q-chip
                    v-for="material in materials"
                    :key="material"
                    square
                    outline
                    color="primary"
                    class="bg-secondary"
                    disable
                >
                    <q-avatar
                        size="20px"
                        style="
                            border-radius: 4px;
                            border: 1px solid #e5e5ea;
                            background-size: cover;
                        "
                        :style="{
                            backgroundImage: `url(${swatchUrl(material)})`,
                        }"
                    />
                    {{ material }}
                </q-chip>
            </div>

            <q-select
                v-model="intendedUse"
                outlined
                :options="intendedUseOptions"
                emit-value
                map-options
                :label="t('buildings.intendedUse')"
                class="q-mb-md"
                disable
            />
        </section>

        <q-btn
            :label="t('buildings.generateRecommendations')"
            color="primary"
            class="full-width"
            unelevated
            no-caps
            disable
        />
    </q-page>
</template>

<script setup lang="ts">
import { useStatus } from '@powersync/vue';
import { computed, ref } from 'vue';
import { useI18n } from 'vue-i18n';
import BuildingDetailsEditor from 'src/components/BuildingDetailsEditor.vue';
import PageHeader from 'src/components/PageHeader.vue';
import PowerSyncQueryState from 'src/components/PowerSyncQueryState.vue';
import type { BuildingCreate } from 'src/lib/buildings';
import { useSyncedBuilding } from 'src/queries/syncedBuildings';

const props = defineProps<{ id: string }>();
const { t } = useI18n();
const status = useStatus();
const { building, isLoading, error: queryError } = useSyncedBuilding(() => props.id);
const editedDetails = ref<BuildingCreate | null>(null);

const buildingName = computed(() =>
    building.value ? building.value.name.trim() || t('buildings.untitled') : t('buildings.title'),
);
const error = computed(
    () => queryError.value ?? (isLoading.value ? status.value.downloadError : undefined),
);

const draft = computed<BuildingCreate | null>({
    get() {
        const current = building.value;
        if (!current) return null;

        return (
            editedDetails.value ?? {
                name: current.name,
                address: current.address,
                latitude: current.latitude,
                longitude: current.longitude,
            }
        );
    },
    set(details) {
        editedDetails.value = details;
    },
});

const buildingType = ref('');
const intendedUse = ref('');
const materials = ref(['Brick_1', 'Concrete_1']);

const buildingTypeOptions = computed(() => [
    { value: 'Residential', label: t('buildings.types.residential') },
    { value: 'Commercial', label: t('buildings.types.commercial') },
    { value: 'Industrial', label: t('buildings.types.industrial') },
    { value: 'Public', label: t('buildings.types.public') },
]);
const intendedUseOptions = computed(() => [
    { value: 'Office', label: t('buildings.uses.office') },
    { value: 'Housing', label: t('buildings.uses.housing') },
    { value: 'Storage', label: t('buildings.uses.storage') },
    { value: 'Mixed', label: t('buildings.uses.mixed') },
]);

function swatchUrl(material: string) {
    // Procedural swatch for the prototype; replace with real texture URLs in production.
    const colors: Record<string, string> = {
        Brick_1: 'c97b63',
        Concrete_1: 'b8b8b8',
        Wood_1: 'd4a373',
    };
    const color = colors[material] ?? '999999';
    return `data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='20' height='20'%3E%3Crect width='20' height='20' fill='%23${color}'/%3E%3C/svg%3E`;
}
</script>
