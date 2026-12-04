<template>
    <div>
        <router-link :to="to" class="block text-dark quick-action">
            <q-card flat bordered class="link-card">
                <q-card-section class="column">
                    <q-avatar
                        square
                        size="48px"
                        font-size="24px"
                        color="white"
                        text-color="primary"
                        class="avatar-icon"
                    >
                        <q-icon :name="icon" aria-hidden="true" />
                    </q-avatar>
                    <div class="text-subtitle1 text-weight-medium q-mt-sm">{{ label }}</div>
                </q-card-section>
            </q-card>
        </router-link>
    </div>
</template>

<script setup lang="ts">
import type { RouteLocationRaw } from 'vue-router';

defineProps<{
    to: RouteLocationRaw;
    icon: string;
    label: string;
}>();
</script>

<style scoped>
.quick-action {
    text-decoration: none;
}
</style>
