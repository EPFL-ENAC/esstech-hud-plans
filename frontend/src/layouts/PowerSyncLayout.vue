<template>
    <q-layout>
        <q-page-container>
            <q-banner v-if="startupFailed" class="bg-red-1 text-negative q-ma-md" role="alert">
                {{ t('powerSync.startupFailed') }}
            </q-banner>
            <router-view v-if="hasDatabase" />
        </q-page-container>
    </q-layout>
</template>

<script setup lang="ts">
import { useI18n } from 'vue-i18n';
import { useRouter } from 'vue-router';
import { usePowerSyncSessionAndProvide } from 'src/composables/usePowerSyncSession';

const { t } = useI18n();
const router = useRouter();
const { hasDatabase, startupFailed } = usePowerSyncSessionAndProvide({
    onSessionEnd(nextOwnerId) {
        if (nextOwnerId === null) {
            void router.replace('/login');
            return;
        }

        // Rerun the auth and terms guard for the new account.
        window.location.reload();
    },
});
</script>
