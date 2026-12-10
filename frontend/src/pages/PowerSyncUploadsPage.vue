<template>
    <q-page class="bg-white text-dark q-pb-xl" style="padding-top: 64px">
        <page-header :title="t('uploads.title')" :back-fallback="{ name: 'app-more' }" />

        <q-toolbar class="uploads-toolbar">
            <video-upload-button ref="uploadButton" />
            <q-btn
                class="full-width q-mt-sm"
                color="primary"
                outline
                no-caps
                icon="videocam"
                :label="t('uploads.record.action')"
                :disable="uploadButton?.isScheduling"
                :to="{ name: 'app-record-upload' }"
                replace
            />
        </q-toolbar>

        <power-sync-uploads-list />
    </q-page>
</template>

<script setup lang="ts">
import { useTemplateRef } from 'vue';
import { useI18n } from 'vue-i18n';
import PageHeader from 'src/components/PageHeader.vue';
import PowerSyncUploadsList from 'src/components/PowerSyncUploadsList.vue';
import VideoUploadButton from 'src/components/VideoUploadButton.vue';

const { t } = useI18n();
const uploadButton = useTemplateRef<InstanceType<typeof VideoUploadButton>>('uploadButton');
</script>

<style scoped>
.uploads-toolbar {
    display: flex;
    gap: 8px;
}
</style>
