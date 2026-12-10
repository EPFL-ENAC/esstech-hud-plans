<template>
    <video-recorder
        :busy="busy"
        :recording-disabled="recordingDisabled"
        :error-message="errorMessage"
        @recorded="onRecorded"
        @discard="openPicker"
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
                :label="
                    t(
                        forReconstruction
                            ? 'reconstructions.fromUpload.openForm'
                            : 'uploads.new.viewUploads',
                    )
                "
                :disable="busy"
                @click="openScheduledUpload"
            />
        </template>
    </video-recorder>
</template>

<script setup lang="ts">
import { computed, onScopeDispose, ref, shallowRef } from 'vue';
import { useI18n } from 'vue-i18n';
import { useRoute, useRouter, type RouteLocationRaw } from 'vue-router';
import VideoRecorder from 'src/components/VideoRecorder.vue';
import { type RecordedVideo, toCapturedVideo } from 'src/lib/captured-video';
import { useScheduleUploadMutation } from 'src/mutations/scheduledUploads';

const props = defineProps<{ forReconstruction?: boolean }>();

const { t } = useI18n();
const route = useRoute();
const router = useRouter();
const {
    mutateAsync: scheduleUpload,
    isLoading: isScheduling,
    data: scheduledId,
} = useScheduleUploadMutation();

const pendingFile = shallowRef<File | null>(null);
const navigating = ref(false);
const errorMessage = ref('');
const busy = computed(() => isScheduling.value || navigating.value);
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
    if (!disposed) await openScheduledUpload();
}

function openPicker(): Promise<void> {
    if (props.forReconstruction) {
        return replaceRoute(
            {
                name: 'app-capture',
                query: { buildingId: route.query.buildingId },
            },
            t('reconstructions.fromUpload.pickerNavigationFailed'),
        );
    }

    return replaceRoute({ name: 'app-uploads' }, t('uploads.record.navigationFailed'));
}

async function openScheduledUpload(): Promise<void> {
    const uploadId = scheduledId.value;
    if (uploadId === undefined) return;

    if (!props.forReconstruction) {
        await openPicker();
        return;
    }

    await replaceRoute(
        {
            name: 'app-capture-upload',
            params: { uploadId },
            query: { buildingId: route.query.buildingId },
        },
        t('reconstructions.fromUpload.navigationFailed'),
    );
}

async function replaceRoute(destination: RouteLocationRaw, failureMessage: string): Promise<void> {
    if (busy.value || disposed) return;

    navigating.value = true;
    errorMessage.value = '';
    try {
        if (await router.replace(destination)) {
            errorMessage.value = failureMessage;
        }
    } catch {
        errorMessage.value = failureMessage;
    } finally {
        navigating.value = false;
    }
}
</script>
