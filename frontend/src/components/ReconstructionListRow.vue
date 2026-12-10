<template>
    <q-expansion-item v-model="expanded" expand-separator>
        <template #header>
            <q-item-section>
                <q-item-label class="text-subtitle1 text-weight-medium">
                    {{
                        t('reconstructions.named', {
                            id: reconstruction.id.slice(0, 8),
                        })
                    }}
                </q-item-label>
                <q-item-label caption>
                    {{ createdDate }}
                </q-item-label>
                <q-item-label>
                    <reconstruction-status-chip
                        :reconstruction="reconstruction"
                        :tooltip="t('reconstructions.attempt')"
                    />
                </q-item-label>
            </q-item-section>
        </template>
        <div class="q-pa-md">
            <slot
                v-if="
                    reconstruction.status !== 'queued' &&
                    reconstruction.status !== 'waiting_for_upload'
                "
                name="video"
                :active="expanded"
            />
            <section
                v-if="showProcessingDetails"
                class="q-my-lg"
                :aria-label="t('processing.details')"
            >
                <q-list class="q-gutter-y-md">
                    <q-item clickable :aria-label="t('processing.details')" :to="links.processing">
                        <q-item-section avatar>
                            <q-avatar
                                square
                                size="48px"
                                font-size="31px"
                                color="white"
                                text-color="primary"
                                class="avatar-icon"
                            >
                                <q-icon name="tune" />
                            </q-avatar>
                        </q-item-section>
                        <q-item-section>
                            <q-item-label class="text-subtitle1 text-weight-medium">
                                {{ t('processing.details') }}
                            </q-item-label>
                            <q-item-label caption>
                                {{ t('processing.detailsDescription') }}
                            </q-item-label>
                        </q-item-section>
                        <q-item-section side>
                            <q-icon name="chevron_right" size="20px" color="dark" />
                        </q-item-section>
                    </q-item>
                </q-list>
            </section>
            <section
                v-else-if="reconstruction.status !== 'cancelled'"
                class="q-my-lg"
                :aria-label="t('plans.associated')"
            >
                <h3 class="text-h6 text-weight-bold q-mt-none q-mb-md">
                    {{ t('plans.associated') }}
                </h3>
                <q-list class="q-gutter-y-md">
                    <q-item
                        v-for="plan in plans"
                        :key="plan.link"
                        clickable
                        :aria-label="t(plan.label)"
                        :disable="!hasSplat"
                        :to="links[plan.link]"
                    >
                        <q-item-section avatar>
                            <q-avatar
                                square
                                size="48px"
                                font-size="31px"
                                color="white"
                                text-color="primary"
                                class="avatar-icon"
                            >
                                <q-icon :name="plan.icon" />
                            </q-avatar>
                        </q-item-section>
                        <q-item-section>
                            <q-item-label class="text-subtitle1 text-weight-medium">
                                {{ t(plan.label) }}
                            </q-item-label>
                            <q-item-label caption>
                                {{ t(plan.description) }}
                            </q-item-label>
                        </q-item-section>
                        <q-item-section side>
                            <q-icon name="chevron_right" size="20px" color="dark" />
                        </q-item-section>
                    </q-item>
                    <q-tooltip v-if="!hasSplat">
                        {{ t('plans.unavailable') }}
                    </q-tooltip>
                </q-list>
            </section>
            <div v-else class="q-my-lg" aria-hidden="true" />
            <q-btn
                :label="t('reconstructions.deleteCapture')"
                outline
                color="negative"
                class="full-width"
                unelevated
                no-caps
                :disable="deleteDisabled"
                @click="emit('requestDelete')"
            />
        </div>
    </q-expansion-item>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import { useI18n } from 'vue-i18n';
import type { RouteLocationRaw } from 'vue-router';
import ReconstructionStatusChip from 'src/components/ReconstructionStatusChip.vue';
import { isReconstructionProcessing, type ReconstructionListItem } from 'src/lib/buildings';

const props = defineProps<{
    reconstruction: ReconstructionListItem;
    links: {
        processing: RouteLocationRaw;
        plan2d: RouteLocationRaw;
        plan3d: RouteLocationRaw;
    };
    deleteDisabled: boolean;
}>();
const expanded = defineModel<boolean>({ required: true });
const emit = defineEmits<{ requestDelete: [] }>();
defineSlots<{ video(props: { active: boolean }): unknown }>();
const { t, locale } = useI18n();

const plans = [
    {
        link: 'plan2d',
        label: 'plans.twoDimensional',
        description: 'plans.twoDimensionalDescription',
        icon: 'crop_square',
    },
    {
        link: 'plan3d',
        label: 'plans.threeDimensional',
        description: 'plans.threeDimensionalDescription',
        icon: 'view_in_ar',
    },
] as const;

const dateFormatter = computed(
    () =>
        new Intl.DateTimeFormat(locale.value, {
            dateStyle: 'medium',
            timeStyle: 'short',
        }),
);
const createdDate = computed(() =>
    dateFormatter.value.format(new Date(props.reconstruction.created_at)),
);
const hasSplat = computed(
    () => props.reconstruction.status === 'completed' && props.reconstruction.splat_path !== null,
);
const showProcessingDetails = computed(
    () =>
        isReconstructionProcessing(props.reconstruction.status) ||
        props.reconstruction.status === 'failed',
);
</script>
