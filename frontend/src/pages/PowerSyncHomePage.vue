<template>
    <q-page class="bg-white text-dark q-pb-xl" style="padding-top: 64px">
        <page-header :back="false" :title="t('navigation.home')" />

        <home-section :title="t('home.quickActions')" :aria-label="t('home.quickActions')">
            <div class="q-px-md">
                <div class="row q-col-gutter-md">
                    <home-quick-action
                        class="col-6"
                        :to="{ name: 'app-capture' }"
                        icon="photo_camera"
                        :label="t('capture.newCapture')"
                    />
                    <home-quick-action
                        class="col-6"
                        :to="{ name: 'app-library' }"
                        icon="list"
                        :label="t('navigation.library')"
                    />
                </div>
            </div>
        </home-section>

        <home-section :title="t('home.inProgress')">
            <power-sync-buildings-list
                reconstruction-status="processing"
                :label="t('home.inProgress')"
                :empty-message="t('home.noInProgress')"
            />
        </home-section>

        <home-section :title="t('home.recent')">
            <power-sync-buildings-list
                reconstruction-status="idle"
                :label="t('home.recent')"
                :empty-message="t('home.noRecent')"
            />
        </home-section>
    </q-page>
</template>

<script setup lang="ts">
import { useI18n } from 'vue-i18n';
import HomeQuickAction from 'src/components/HomeQuickAction.vue';
import HomeSection from 'src/components/HomeSection.vue';
import PageHeader from 'src/components/PageHeader.vue';
import PowerSyncBuildingsList from 'src/components/PowerSyncBuildingsList.vue';

defineOptions({ name: 'PowerSyncHomePage' });

const { t } = useI18n();
</script>
