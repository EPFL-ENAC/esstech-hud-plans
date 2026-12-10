<template>
    <q-page class="bg-white text-dark q-pb-xl" style="padding-top: 64px">
        <page-header
            :title="t('reconstructions.fromUpload.title')"
            :back-fallback="{ name: 'app-home' }"
        />
        <power-sync-uploads-list :get-selected-upload-route="getSelectedUploadRoute" />
    </q-page>
</template>

<script setup lang="ts">
import { useI18n } from 'vue-i18n';
import { useRoute, type RouteLocationRaw } from 'vue-router';
import PageHeader from 'src/components/PageHeader.vue';
import PowerSyncUploadsList from 'src/components/PowerSyncUploadsList.vue';

const { t } = useI18n();
const route = useRoute();

function getSelectedUploadRoute(uploadId: string): RouteLocationRaw {
    return {
        name: 'app-capture-upload',
        params: { uploadId },
        query: { buildingId: route.query.buildingId },
    };
}
</script>
