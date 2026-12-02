<template>
    <q-item clickable :to="to">
        <q-item-section avatar>
            <q-avatar square size="72px" color="white" text-color="primary" class="avatar-icon">
                <floor-plan-thumb />
            </q-avatar>
        </q-item-section>

        <q-item-section>
            <q-item-label class="building-name text-subtitle1 text-weight-medium">
                {{ building.name.trim() || t('buildings.untitled') }}
            </q-item-label>
            <q-item-label caption>
                {{ t('buildings.list.created', { date: createdDate }) }}
            </q-item-label>
            <q-item-label>
                <reconstruction-status-chip :reconstruction="building.latest_reconstruction" />
            </q-item-label>
        </q-item-section>

        <q-item-section side>
            <q-icon name="chevron_right" size="20px" color="dark" />
        </q-item-section>
    </q-item>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import { useI18n } from 'vue-i18n';
import type { RouteLocationRaw } from 'vue-router';
import FloorPlanThumb from 'src/components/FloorPlanThumb.vue';
import ReconstructionStatusChip from 'src/components/ReconstructionStatusChip.vue';
import type { BuildingListItem } from 'src/lib/buildings';

const props = defineProps<{ building: BuildingListItem; to: RouteLocationRaw }>();
const { t, locale } = useI18n();

const dateFormatter = computed(
    () =>
        new Intl.DateTimeFormat(locale.value, {
            year: 'numeric',
            month: 'short',
            day: 'numeric',
        }),
);
const createdDate = computed(() => dateFormatter.value.format(new Date(props.building.created_at)));
</script>

<style scoped>
.building-name {
    overflow-wrap: anywhere;
}
</style>
