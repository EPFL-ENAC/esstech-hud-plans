<template>
    <q-page-sticky expand position="top" class="page-header-sticky">
        <q-toolbar class="page-header q-px-md">
            <q-btn
                v-if="back"
                flat
                dense
                no-caps
                color="primary"
                icon="arrow_back"
                :label="t('common.back')"
                @click="goBack"
            />
            <q-toolbar-title class="page-header-title text-weight-bold">
                <slot name="title">{{ title }}</slot>
            </q-toolbar-title>
            <slot />
        </q-toolbar>
    </q-page-sticky>
</template>

<script setup lang="ts">
import { useRouter, type RouteLocationRaw } from 'vue-router';
import { useI18n } from 'vue-i18n';

const { t } = useI18n();

const props = withDefaults(
    defineProps<{
        title?: string;
        back?: boolean;
        backFallback?: RouteLocationRaw | null;
    }>(),
    {
        title: '',
        back: true,
    },
);

const router = useRouter();

function goBack() {
    if (props.backFallback && typeof router.options.history.state.back !== 'string') {
        void router.replace(props.backFallback);
        return;
    }

    router.back();
}
</script>

<style scoped>
.page-header-sticky {
    z-index: 1500;
}

.page-header {
    padding-top: calc(8px + env(safe-area-inset-top));
    padding-left: calc(16px + env(safe-area-inset-left));
    padding-right: calc(16px + env(safe-area-inset-right));
    background-color: #ffffff;
    border-bottom: 1px solid #e5e5ea;
}

.page-header-title {
    font-size: 18px;
}

/* All header action buttons (back button and slot buttons such as New
   Capture) share one size. */
.page-header :deep(.q-btn) {
    font-size: 16px;
}
</style>
