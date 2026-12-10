<template>
    <q-page class="bg-white text-dark q-pb-xl" style="padding-top: 64px">
        <page-header
            :title="t('reconstructions.fromUpload.title')"
            :back-fallback="{ name: 'app-home' }"
        />

        <q-toolbar class="upload-toolbar">
            <video-upload-button ref="uploadButton" @scheduled="onScheduled" />
            <q-btn
                color="primary"
                outline
                no-caps
                icon="videocam"
                :label="t('uploads.record.action')"
                :disable="uploadButton?.isScheduling"
                :to="{
                    name: 'app-capture-record',
                    query: { buildingId: route.query.buildingId },
                }"
            />
        </q-toolbar>

        <power-sync-uploads-list :get-selected-upload-route="getSelectedUploadRoute" />
    </q-page>
</template>

<script setup lang="ts">
import { useTemplateRef } from 'vue';
import { useI18n } from 'vue-i18n';
import { useRoute, useRouter, type RouteLocationRaw } from 'vue-router';
import PageHeader from 'src/components/PageHeader.vue';
import PowerSyncUploadsList from 'src/components/PowerSyncUploadsList.vue';
import VideoUploadButton from 'src/components/VideoUploadButton.vue';

const { t } = useI18n();
const route = useRoute();
const router = useRouter();
const uploadButton = useTemplateRef<InstanceType<typeof VideoUploadButton>>('uploadButton');

function getSelectedUploadRoute(uploadId: string): RouteLocationRaw {
    return {
        name: 'app-capture-upload',
        params: { uploadId },
        query: { buildingId: route.query.buildingId },
    };
}

function onScheduled(uploadId: string): void {
    void router.push(getSelectedUploadRoute(uploadId));
}
</script>

<style scoped>
.upload-toolbar {
    display: flex;
    gap: 8px;
}
</style>
