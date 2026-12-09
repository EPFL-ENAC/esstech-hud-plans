<template>
    <video-recorder
        :busy="busy"
        :recording-disabled="recordingDisabled"
        :error-message="errorMessage"
        @recorded="onRecorded"
        @discard="openUploads"
    >
        <template #error-actions>
            <q-btn
                v-if="pendingFile"
                flat
                no-caps
                :label="t('common.retry')"
                :disable="busy"
                @click="queueRecording"
            />
            <q-btn
                v-else-if="scheduledId !== undefined"
                flat
                no-caps
                :label="t('uploads.new.viewUploads')"
                :disable="busy"
                @click="openUploads"
            />
        </template>
    </video-recorder>
</template>

<script setup lang="ts">
import { computed, onScopeDispose, ref, shallowRef } from 'vue';
import { useI18n } from 'vue-i18n';
import { useRouter } from 'vue-router';
import VideoRecorder from 'src/components/VideoRecorder.vue';
import { type RecordedVideo, toCapturedVideo } from 'src/lib/captured-video';
import { useScheduleUploadMutation } from 'src/mutations/scheduledUploads';

const { t } = useI18n();
const router = useRouter();
const {
    mutateAsync: scheduleUpload,
    isLoading: isScheduling,
    data: scheduledId,
} = useScheduleUploadMutation();

const pendingFile = shallowRef<File | null>(null);
const returning = ref(false);
const errorMessage = ref('');
const busy = computed(() => isScheduling.value || returning.value);
const recordingDisabled = computed(
    () => pendingFile.value !== null || scheduledId.value !== undefined,
);

let disposed = false;
onScopeDispose(() => {
    disposed = true;
});

async function onRecorded(recording: RecordedVideo): Promise<void> {
    if (busy.value || recordingDisabled.value) return;

    try {
        pendingFile.value = toCapturedVideo(recording, null).file;
    } catch (error) {
        errorMessage.value = error instanceof Error ? error.message : t('capture.openFailed');
        return;
    }

    await queueRecording();
}

async function queueRecording(): Promise<void> {
    const file = pendingFile.value;
    if (!file || busy.value) return;

    errorMessage.value = '';
    try {
        await scheduleUpload(file);
    } catch {
        errorMessage.value = t('uploads.scheduleFailed');
        return;
    }

    pendingFile.value = null;
    if (!disposed) await openUploads();
}

async function openUploads(): Promise<void> {
    if (busy.value) return;

    returning.value = true;
    errorMessage.value = '';
    try {
        if (await router.replace({ name: 'app-uploads' })) {
            errorMessage.value = t('uploads.record.navigationFailed');
        }
    } catch {
        errorMessage.value = t('uploads.record.navigationFailed');
    } finally {
        returning.value = false;
    }
}
</script>
