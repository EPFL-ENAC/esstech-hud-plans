<template>
    <q-item :role="to ? 'link' : 'listitem'" :clickable="clickable" :to="to" class="q-py-md">
        <q-item-section avatar top>
            <q-icon name="movie" color="primary" size="32px" aria-hidden="true" />
        </q-item-section>
        <q-item-section>
            <q-item-label class="upload-text text-subtitle1 text-weight-medium">
                {{ upload.filename }}
            </q-item-label>
            <q-item-label v-if="upload.name.trim() && upload.name !== 'TODO'" class="upload-text">
                {{ upload.name }}
            </q-item-label>
            <q-item-label v-if="upload.description.trim()" class="upload-text">
                {{ upload.description }}
            </q-item-label>
            <q-item-label caption class="upload-metadata">
                <span>{{ formatFileSize(upload.size_bytes, locale) }}</span>
                <span>{{ t('uploads.created', { date: formatDate(upload.created_at) }) }}</span>
                <span v-if="upload.uploaded_at">
                    {{ t('uploads.uploaded', { date: formatDate(upload.uploaded_at) }) }}
                </span>
            </q-item-label>
        </q-item-section>
        <q-item-section side top>
            <q-chip dense outline :color="statusColors[upload.status]" class="q-ma-none">
                {{ uploadStatusLabel(upload) }}
            </q-chip>
            <div v-if="$slots.action" class="q-mt-sm">
                <slot name="action" />
            </div>
        </q-item-section>
    </q-item>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import { useI18n } from 'vue-i18n';
import type { RouteLocationRaw } from 'vue-router';
import { formatFileSize } from 'src/lib/utils/formatFileSize';
import type { UploadListEntry } from 'src/queries/syncedUploads';

defineProps<{
    upload: UploadListEntry;
    clickable?: boolean;
    to?: RouteLocationRaw | undefined;
}>();

defineSlots<{
    action?(): unknown;
}>();

const { t, locale } = useI18n();
const statusColors: Record<UploadListEntry['status'], string> = {
    queued: 'grey-7',
    pending: 'grey-7',
    uploaded: 'positive',
    failed: 'negative',
};
const dateFormatter = computed(
    () =>
        new Intl.DateTimeFormat(locale.value, {
            year: 'numeric',
            month: 'short',
            day: 'numeric',
            hour: '2-digit',
            minute: '2-digit',
        }),
);
const percentFormatter = computed(
    () => new Intl.NumberFormat(locale.value, { style: 'percent', maximumFractionDigits: 0 }),
);

function formatDate(value: string): string {
    return dateFormatter.value.format(new Date(value));
}

function uploadStatusLabel(upload: UploadListEntry): string {
    if (upload.status !== 'pending') return t(`uploads.status.${upload.status}`);

    const ratio = upload.size_bytes > 0 ? upload.uploaded_bytes / upload.size_bytes : 0;
    return percentFormatter.value.format(Math.min(1, Math.max(0, ratio)));
}
</script>

<style scoped>
.upload-text {
    overflow-wrap: anywhere;
}

.upload-metadata {
    display: flex;
    flex-wrap: wrap;
    gap: 0.25rem 1rem;
}
</style>
