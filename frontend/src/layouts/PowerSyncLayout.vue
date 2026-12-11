<template>
    <q-layout view="hhh Lpr lFf" class="app-layout">
        <q-page-container>
            <q-banner
                v-if="startupFailed && (!fullscreen || !hasDatabase)"
                class="bg-red-1 text-negative q-ma-md"
                role="alert"
            >
                {{ t('powerSync.startupFailed') }}
            </q-banner>
            <router-view v-if="hasDatabase" v-slot="{ Component }">
                <keep-alive :include="['PowerSyncHomePage', 'PowerSyncLibraryPage']">
                    <component
                        :is="showHomeBehindDrawer ? PowerSyncHomePage : Component"
                        v-bind="showMapBehindDrawer ? { showMapBehindDrawer: true } : {}"
                    />
                </keep-alive>
            </router-view>
        </q-page-container>

        <q-footer v-if="!fullscreen && $q.screen.lt.md" bordered class="bg-white footer-tabs">
            <q-tabs
                :model-value="activeTab"
                no-caps
                align="justify"
                active-color="primary"
                indicator-color="transparent"
                class="text-grey-7"
            >
                <q-tab
                    v-for="tab in tabs"
                    :key="tab.name"
                    :name="tab.name"
                    :icon="tab.icon"
                    :label="t(tab.label)"
                    @click="router.push({ name: tab.name })"
                />
            </q-tabs>
        </q-footer>

        <q-drawer
            v-if="!fullscreen"
            side="left"
            show-if-above
            :breakpoint="1024"
            bordered
            :width="220"
        >
            <div class="q-pa-md text-subtitle2 text-weight-medium text-grey-8">
                {{ t('navigation.title') }}
            </div>
            <q-list padding>
                <q-item
                    v-for="tab in tabs"
                    :key="tab.name"
                    clickable
                    v-ripple
                    :active="activeTab === tab.name"
                    :to="{ name: tab.name }"
                >
                    <q-item-section avatar>
                        <q-icon :name="tab.icon" />
                    </q-item-section>
                    <q-item-section>{{ t(tab.label) }}</q-item-section>
                </q-item>
            </q-list>
        </q-drawer>

        <div
            v-if="!fullscreen"
            class="detail-drawer-scrim"
            :class="{ 'detail-drawer-scrim--open': detailOpen }"
            aria-hidden="true"
            @mousedown.stop.prevent
            @touchstart.stop.prevent
            @touchmove.stop.prevent
            @wheel.stop.prevent
        ></div>

        <q-drawer
            v-if="!fullscreen"
            :model-value="detailOpen"
            side="right"
            overlay
            :bordered="!$q.screen.lt.md"
            :breakpoint="0"
            :width="$q.screen.lt.md ? $q.screen.width : 650"
            :style="$q.screen.lt.md ? { bottom: 'var(--footer-height)' } : undefined"
            @update:model-value="onDetailChanged"
        >
            <q-page-container>
                <router-view v-if="hasDatabase" name="detail" v-slot="{ Component, route }">
                    <component :is="Component" :key="route.path" />
                </router-view>
            </q-page-container>
        </q-drawer>
    </q-layout>
</template>

<script setup lang="ts">
import { useQuasar } from 'quasar';
import { computed, ref, watch } from 'vue';
import { useI18n } from 'vue-i18n';
import { useRoute, useRouter } from 'vue-router';
import { usePowerSyncSessionAndProvide } from 'src/composables/usePowerSyncSession';
import PowerSyncHomePage from 'src/pages/PowerSyncHomePage.vue';

const { t } = useI18n();
const $q = useQuasar();
const route = useRoute();
const router = useRouter();
const { hasDatabase, startupFailed } = usePowerSyncSessionAndProvide({
    onUploadRejected(messageKey) {
        $q.notify({ type: 'negative', message: t(messageKey) });
    },
    onSessionEnd(nextOwnerId) {
        if (nextOwnerId === null) {
            void router.replace('/login');
            return;
        }

        // Rerun the auth and terms guard for the new account.
        window.location.reload();
    },
});

const tabs = [
    { name: 'app-home', icon: 'home', label: 'navigation.home' },
    { name: 'app-capture', icon: 'photo_camera', label: 'navigation.capture' },
    { name: 'app-library', icon: 'list', label: 'navigation.library' },
    { name: 'app-more', icon: 'more_horiz', label: 'navigation.more' },
] as const;
const drawerBackground = ref<'app-home' | 'app-library' | 'app-library-map'>('app-library');
const fullscreen = computed(() => route.meta.fullscreen === true);
const isLibraryDrawer = computed(
    () => route.meta.drawer === true && route.meta.appTab === 'app-library',
);
const showHomeBehindDrawer = computed(
    () => isLibraryDrawer.value && drawerBackground.value === 'app-home',
);
const showMapBehindDrawer = computed(
    () => isLibraryDrawer.value && drawerBackground.value === 'app-library-map',
);
const activeTab = computed(() =>
    showHomeBehindDrawer.value
        ? 'app-home'
        : tabs.find((tab) => tab.name === route.meta.appTab)?.name,
);
const detailOpen = ref(false);
let lastNavigationAt = 0;

watch(
    () => route.fullPath,
    () => {
        lastNavigationAt = Date.now();
        detailOpen.value = route.meta.drawer === true;
        if (!detailOpen.value) {
            drawerBackground.value =
                route.name === 'app-home' || route.name === 'app-library-map'
                    ? route.name
                    : 'app-library';
        }
    },
    { immediate: true, flush: 'sync' },
);

function onDetailChanged(opened: boolean) {
    if (opened) {
        detailOpen.value = true;
        return;
    }

    // Quasar can emit a close while processing a route change.
    if (Date.now() - lastNavigationAt < 300) return;

    if (route.meta.drawer === true) {
        const name = route.meta.appTab === 'app-more' ? 'app-more' : drawerBackground.value;
        void router.replace({ name });
    }
}
</script>

<style scoped>
.app-layout {
    --footer-height: calc(56px + env(safe-area-inset-bottom));
}

.footer-tabs .q-tabs,
.footer-tabs .q-tab {
    min-height: 56px;
}

.footer-tabs {
    padding-bottom: env(safe-area-inset-bottom);
    padding-left: env(safe-area-inset-left);
    padding-right: env(safe-area-inset-right);
}

/* Clear the left navigation offset inside the detail drawer. */
:deep(.q-drawer--right .q-page-container) {
    padding: 0 !important;
}

:deep(.q-drawer--right .q-page-sticky) {
    left: 0 !important;
}

.detail-drawer-scrim {
    position: fixed;
    inset: 0;
    z-index: 1999;
    background: rgba(0, 0, 0, 0.4);
    opacity: 0;
    pointer-events: none;
    user-select: none;
    transition: opacity 0.12s;
}

.detail-drawer-scrim--open {
    opacity: 1;
    pointer-events: auto;
}
</style>
