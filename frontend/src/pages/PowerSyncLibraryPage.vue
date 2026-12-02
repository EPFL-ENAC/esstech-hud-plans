<template>
    <q-page class="bg-white text-dark q-pb-xl" style="padding-top: 64px">
        <page-header :back="false" :title="t('navigation.library')">
            <q-btn
                flat
                no-caps
                color="primary"
                :label="t('capture.newCapture')"
                :to="{ name: 'app-capture' }"
            />
        </page-header>

        <q-tabs
            :model-value="tab"
            no-caps
            indicator-color="primary"
            align="left"
            bordered
            class="q-px-md q-mb-md"
            @update:model-value="selectTab"
        >
            <q-tab name="list" :label="t('common.list')" />
            <q-tab name="map" :label="t('common.map')" />
        </q-tabs>

        <q-input
            v-show="tab === 'list'"
            v-model="search"
            :debounce="300"
            clearable
            outlined
            rounded
            :placeholder="t('buildings.search')"
            :aria-label="t('buildings.search')"
            class="q-mx-md q-mb-md"
        >
            <template #prepend>
                <q-icon name="search" />
            </template>
        </q-input>

        <power-sync-buildings-list v-show="tab === 'list'" :search="search" />
        <div v-if="tab === 'map'" class="q-px-md">
            <q-card flat bordered square class="bg-grey-2 map-placeholder" aria-hidden="true" />
        </div>
    </q-page>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue';
import { useI18n } from 'vue-i18n';
import { useRoute, useRouter } from 'vue-router';
import PageHeader from 'src/components/PageHeader.vue';
import PowerSyncBuildingsList from 'src/components/PowerSyncBuildingsList.vue';

defineOptions({ name: 'PowerSyncLibraryPage' });

const { t } = useI18n();
const route = useRoute();
const router = useRouter();
const search = ref<string | null>(null);
const tab = computed(() => (route.name === 'app-library-map' ? 'map' : 'list'));

function selectTab(value: 'list' | 'map') {
    void router.push({ name: value === 'map' ? 'app-library-map' : 'app-library' });
}
</script>

<style scoped>
.map-placeholder {
    height: clamp(320px, 65vh, 600px);
}
</style>
