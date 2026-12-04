<template>
    <q-page class="bg-white text-dark q-pb-xl" style="padding-top: 64px">
        <page-header :title="title" :back-fallback="{ name: 'app-library' }" />

        <PowerSyncQueryState
            class="building-query"
            :is-loading="isLoading"
            :error="error"
            :loading-message="t('buildings.loading')"
            :error-message="t('buildings.loadFailed')"
        >
            <template #pending>
                <div class="q-px-md" aria-hidden="true">
                    <q-skeleton type="text" width="60%" class="q-mb-md" />
                    <div class="row q-gutter-sm q-mb-lg">
                        <q-skeleton type="QChip" />
                        <q-skeleton type="QChip" />
                    </div>
                    <q-skeleton height="160px" square />
                </div>
            </template>

            <template v-if="building">
                <section class="q-mb-lg q-px-md">
                    <q-expansion-item
                        :label="t('buildings.buildingInformation')"
                        icon="info"
                        expand-separator
                        class="building-info"
                    >
                        <div class="q-pa-md">
                            <p v-if="building.address" class="building-address">
                                {{ building.address }}
                            </p>
                            <div
                                v-if="building.latitude !== null && building.longitude !== null"
                                class="row wrap items-center q-gutter-sm"
                            >
                                <q-chip outline color="primary" class="bg-teal-1">
                                    {{
                                        t('buildings.latitude', {
                                            latitude: building.latitude.toFixed(6),
                                        })
                                    }}
                                </q-chip>
                                <q-chip outline color="primary" class="bg-teal-1">
                                    {{
                                        t('buildings.longitude', {
                                            longitude: building.longitude.toFixed(6),
                                        })
                                    }}
                                </q-chip>
                            </div>
                            <p v-else class="text-grey-7">
                                {{ t('buildings.coordinatesNotSet') }}
                            </p>
                            <building-location-map
                                class="q-my-md"
                                :latitude="building.latitude"
                                :longitude="building.longitude"
                            />
                            <q-btn
                                :label="t('common.edit')"
                                icon="edit"
                                color="primary"
                                class="full-width"
                                unelevated
                                no-caps
                                :to="{ name: 'app-building-edit', params: { id: building.id } }"
                            />
                        </div>
                    </q-expansion-item>
                </section>

                <PowerSyncBuildingReconstructions :building-id="building.id" />
            </template>

            <p v-else class="q-mx-md text-negative" role="alert">
                {{ t('buildings.notFound') }}
            </p>
        </PowerSyncQueryState>
    </q-page>
</template>

<script setup lang="ts">
import { useStatus } from '@powersync/vue';
import { computed } from 'vue';
import { useI18n } from 'vue-i18n';
import BuildingLocationMap from 'src/components/BuildingLocationMap.vue';
import PageHeader from 'src/components/PageHeader.vue';
import PowerSyncBuildingReconstructions from 'src/components/PowerSyncBuildingReconstructions.vue';
import PowerSyncQueryState from 'src/components/PowerSyncQueryState.vue';
import { useSyncedBuilding } from 'src/queries/syncedBuildings';

const props = defineProps<{ id: string }>();
const { t } = useI18n();
const status = useStatus();
const { building, isLoading, error: queryError } = useSyncedBuilding(() => props.id);

const title = computed(() =>
    building.value ? building.value.name.trim() || t('buildings.untitled') : t('buildings.title'),
);
const error = computed(
    () => queryError.value ?? (isLoading.value ? status.value.downloadError : undefined),
);
</script>

<style scoped>
.building-query :deep(.query-error) {
    margin-inline: 1rem;
}

.building-address {
    overflow-wrap: anywhere;
    margin-top: 0;
}

.building-info {
    border: 1px solid rgba(0, 0, 0, 0.12);
    border-radius: 4px;
    overflow: hidden;
}
</style>
