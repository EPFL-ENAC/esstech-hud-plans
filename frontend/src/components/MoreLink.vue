<template>
    <q-card flat bordered role="listitem">
        <q-item clickable v-ripple :to="to" role="link">
            <q-item-section>
                <q-item-label class="text-subtitle1 text-weight-medium">
                    {{ label }}
                </q-item-label>
            </q-item-section>
            <q-item-section side>
                <q-icon name="chevron_right" size="20px" color="dark" aria-hidden="true" />
            </q-item-section>
        </q-item>
    </q-card>
</template>

<script setup lang="ts">
import type { RouteLocationRaw } from 'vue-router';

defineProps<{
    label: string;
    to: RouteLocationRaw;
}>();
</script>
