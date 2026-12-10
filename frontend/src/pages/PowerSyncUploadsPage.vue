<template>
    <q-page class="bg-white text-dark q-pb-xl" style="padding-top: 64px">
        <page-header :title="t('uploads.title')" :back-fallback="{ name: 'app-more' }" />

        <div class="q-px-md q-pt-md">
            <file-picker-button
                :model-value="null"
                accept="video/*"
                :disable="isScheduling"
                @update:model-value="onFileSelected"
            />
            <q-btn
                class="full-width q-mt-sm"
                color="primary"
                outline
                no-caps
                icon="videocam"
                :label="t('uploads.record.action')"
                :disable="isScheduling"
                :to="{ name: 'app-record-upload' }"
                replace
            />
            <p v-if="scheduleError" class="text-negative q-mt-sm q-mb-none" role="alert">
                {{ t('uploads.scheduleFailed') }}
            </p>
        </div>

        <power-sync-uploads-list />
    </q-page>
</template>

<script setup lang="ts">
import { useI18n } from 'vue-i18n';
import FilePickerButton from 'src/components/FilePickerButton.vue';
import PageHeader from 'src/components/PageHeader.vue';
import PowerSyncUploadsList from 'src/components/PowerSyncUploadsList.vue';
import { useScheduleUploadMutation } from 'src/mutations/scheduledUploads';

const { t } = useI18n();
const {
    mutate: scheduleUpload,
    isLoading: isScheduling,
    error: scheduleError,
} = useScheduleUploadMutation();

function onFileSelected(file: File | null): void {
    if (file && !isScheduling.value) scheduleUpload(file);
}
</script>
