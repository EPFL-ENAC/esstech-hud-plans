<template>
    <q-page class="bg-white text-dark q-pb-xl" style="padding-top: 64px">
        <page-header
            :title="t(titleKey)"
            :back="back"
            :back-fallback="route.meta.drawer === true ? { name: 'app-library' } : null"
        />
        <div class="q-pa-md">
            <q-card
                flat
                bordered
                square
                class="bg-grey-2"
                style="height: 160px"
                aria-hidden="true"
            />
        </div>
    </q-page>
</template>

<script setup lang="ts">
import { useI18n } from 'vue-i18n';
import { useRoute } from 'vue-router';
import PageHeader from 'src/components/PageHeader.vue';

defineProps<{ titleKey: string; back?: boolean }>();

const { t } = useI18n();
const route = useRoute();
</script>
