<template>
    <buildings-map :locations="data ?? []" :building-route="buildingRoute">
        <query-state-switcher
            :state="state"
            :async-status="asyncStatus"
            :retry="refetch"
            :loading-message="t('buildings.map.loading')"
            :error-message="data ? t('buildings.map.refreshFailed') : t('buildings.map.loadFailed')"
        >
            <template #pending>
                <div class="q-py-xl text-center">
                    <q-spinner color="primary" size="2em" class="q-mr-sm" />
                    {{ t('buildings.map.loading') }}
                </div>
            </template>
            <template #refreshing>
                <div class="text-grey-7">
                    <q-spinner color="primary" class="q-mr-sm" />
                    {{ t('buildings.map.refreshing') }}
                </div>
            </template>
            <template #success="{ data: locations }">
                <p v-if="locations.length === 0" class="text-grey-7" role="status">
                    {{ t('buildings.map.empty') }}
                </p>
            </template>
        </query-state-switcher>
    </buildings-map>
</template>

<script setup lang="ts">
import { useI18n } from 'vue-i18n';
import BuildingsMap from 'src/components/BuildingsMap.vue';
import QueryStateSwitcher from 'src/components/QueryStateSwitcher.vue';
import { useBuildingLocationsQuery } from 'src/queries/buildings';

const { t } = useI18n();
const { data, state, asyncStatus, refetch } = useBuildingLocationsQuery();

function buildingRoute(id: string) {
    return `/building/${id}`;
}
</script>
