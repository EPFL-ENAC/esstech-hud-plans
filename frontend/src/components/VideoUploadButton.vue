<template>
    <div>
        <file-picker-button accept="video/*" :disable="isScheduling" @selected="onFileSelected" />
        <p v-if="scheduleError" class="text-negative q-mt-sm q-mb-none" role="alert">
            {{ t('uploads.scheduleFailed') }}
        </p>
    </div>
</template>

<script setup lang="ts">
import { useI18n } from 'vue-i18n';
import FilePickerButton from 'src/components/FilePickerButton.vue';
import { useScheduleUploadMutation } from 'src/mutations/scheduledUploads';

const emit = defineEmits<{ scheduled: [uploadId: string] }>();
const { t } = useI18n();
const {
    mutateAsync: scheduleUpload,
    isLoading: isScheduling,
    error: scheduleError,
} = useScheduleUploadMutation();

async function onFileSelected(file: File): Promise<void> {
    if (isScheduling.value) return;

    const uploadId = await scheduleUpload(file).catch(() => undefined);
    if (uploadId !== undefined) emit('scheduled', uploadId);
}

defineExpose({ isScheduling });
</script>
