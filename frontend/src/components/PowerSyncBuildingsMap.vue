<template>
    <buildings-map :locations="locations" :building-route="buildingRoute">
        <power-sync-query-state
            :is-loading="isLoading"
            :error="error"
            :loading-message="t('buildings.map.loading')"
            :error-message="t('buildings.map.loadFailed')"
        >
            <template #pending>
                <div class="q-py-xl text-center">
                    <q-spinner color="primary" size="2em" class="q-mr-sm" />
                    {{ t('buildings.map.loading') }}
                </div>
            </template>
            <p v-if="locations.length === 0" class="text-grey-7" role="status">
                {{ t('buildings.map.empty') }}
            </p>
        </power-sync-query-state>
    </buildings-map>
</template>

<script setup lang="ts">
import { useStatus } from '@powersync/vue';
import { computed } from 'vue';
import { useI18n } from 'vue-i18n';
import BuildingsMap from 'src/components/BuildingsMap.vue';
import PowerSyncQueryState from 'src/components/PowerSyncQueryState.vue';
import { useSyncedBuildingLocations } from 'src/queries/syncedBuildings';

const { t } = useI18n();
const syncStatus = useStatus();
const { data: locations, isLoading, error: queryError } = useSyncedBuildingLocations();
const error = computed(
    () => queryError.value ?? (isLoading.value ? syncStatus.value.downloadError : undefined),
);

function buildingRoute(id: string) {
    return { name: 'app-building', params: { id } };
}
</script>
