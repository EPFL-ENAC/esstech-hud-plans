<template>
    <section :aria-label="label ?? t('navigation.library')">
        <PowerSyncQueryState
            class="buildings-query"
            :is-loading="isLoading"
            :error="error"
            :loading-message="t('common.queryLoading')"
            :error-message="
                t(total > 0 ? 'buildings.list.refreshFailed' : 'buildings.list.loadFailed')
            "
        >
            <template #pending>
                <q-list separator class="my-buildings-list">
                    <q-item v-for="index in 3" :key="index" aria-hidden="true">
                        <q-item-section avatar>
                            <q-skeleton width="72px" height="72px" square />
                        </q-item-section>
                        <q-item-section>
                            <q-skeleton type="text" width="60%" />
                            <q-skeleton type="text" width="40%" />
                        </q-item-section>
                    </q-item>
                </q-list>
            </template>
            <q-list v-if="buildings.length" separator class="my-buildings-list">
                <BuildingListRow
                    v-for="building in buildings"
                    :key="building.id"
                    :building="building"
                    :to="{ name: 'app-building', params: { id: building.id } }"
                />
            </q-list>
            <p v-else class="q-px-md text-grey-7" role="status">
                {{ resolvedEmptyMessage }}
            </p>
        </PowerSyncQueryState>

        <nav
            v-if="total > 0"
            :aria-label="
                label ? t('home.pagination', { section: label }) : t('buildings.list.pagination')
            "
            class="row justify-center q-pa-md"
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
import { useStatus } from '@powersync/vue';
import { computed, ref, watch } from 'vue';
import { useI18n } from 'vue-i18n';
import BuildingListRow from 'src/components/BuildingListRow.vue';
import PowerSyncQueryState from 'src/components/PowerSyncQueryState.vue';
import type { ReconstructionStatusFilter } from 'src/lib/buildings';
import { useSyncedBuildings } from 'src/queries/syncedBuildings';

const props = defineProps<{
    search?: string | null;
    reconstructionStatus?: ReconstructionStatusFilter;
    label?: string;
    emptyMessage?: string;
}>();
const { t } = useI18n();
const syncStatus = useStatus();
const page = ref(1);
const pageSize = 20;
const searchTerm = computed(() => props.search?.trim().toLowerCase() ?? '');
const resolvedEmptyMessage = computed(
    () =>
        props.emptyMessage ??
        t(searchTerm.value ? 'buildings.list.noMatches' : 'buildings.list.empty'),
);
const {
    buildings,
    total,
    isLoading: isQueryLoading,
    error: queryError,
} = useSyncedBuildings(() => ({
    searchTerm: searchTerm.value,
    reconstructionStatus: props.reconstructionStatus ?? null,
    limit: pageSize,
    offset: (page.value - 1) * pageSize,
}));
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / pageSize)));
const isLoading = computed(
    () => isQueryLoading.value || (total.value > 0 && !buildings.value.length),
);
const error = computed(
    () => queryError.value ?? (isQueryLoading.value ? syncStatus.value.downloadError : undefined),
);
watch(
    [searchTerm, () => props.reconstructionStatus],
    () => {
        page.value = 1;
    },
    { flush: 'sync' },
);

watch(pageCount, (lastPage) => {
    page.value = Math.min(page.value, lastPage);
});
</script>

<style scoped>
.buildings-query :deep(.query-error) {
    margin-inline: 1rem;
}

.my-buildings-list {
    border-top: 1px solid rgba(0, 0, 0, 0.12);
    border-bottom: 1px solid rgba(0, 0, 0, 0.12);
}
</style>
