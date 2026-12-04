<template>
    <div class="column items-center text-center q-mt-lg">
        <q-circular-progress
            show-value
            :value="percentage"
            size="140px"
            :thickness="0.08"
            :color="isFailureState ? 'negative' : 'primary'"
            track-color="grey-3"
        >
            <span
                class="text-h4 text-weight-medium"
                :class="isFailureState ? 'text-negative' : 'text-primary'"
            >
                {{ percentage }}%
            </span>
        </q-circular-progress>

        <h2 class="text-h6 text-weight-bold q-mb-sm q-mt-lg">
            <slot name="status" :percentage="percentage" />
        </h2>

        <slot name="actions" :is-failure-state="isFailureState" />

        <q-banner v-if="isFailureState" rounded class="bg-negative text-white text-left q-pa-md">
            {{ reconstruction?.error_message ?? t('processing.notice') }}
        </q-banner>
        <q-banner
            v-else-if="reconstruction?.status !== 'completed'"
            rounded
            class="bg-secondary text-primary text-left q-pa-md"
        >
            {{ t('processing.notice') }}
        </q-banner>
    </div>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import { useI18n } from 'vue-i18n';
import type { Reconstruction } from 'src/lib/buildings';

const props = defineProps<{
    reconstruction?: Pick<Reconstruction, 'progress' | 'status' | 'error_message'> | undefined;
}>();

defineSlots<{
    status(props: { percentage: number }): unknown;
    actions?(props: { isFailureState: boolean }): unknown;
}>();

const { t } = useI18n();
const percentage = computed(() => Math.round((props.reconstruction?.progress ?? 0) * 100));
const isFailureState = computed(() => {
    const status = props.reconstruction?.status;
    return status === 'failed' || status === 'cancelled' || status === 'crashed';
});
</script>
