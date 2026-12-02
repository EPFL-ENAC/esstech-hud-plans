<template>
    <div class="query-state-switcher" :aria-busy="isLoading && !error">
        <div v-if="error" class="query-error" role="alert">
            {{ errorMessage }}
        </div>
        <div v-else-if="isLoading" role="status" :aria-label="loadingMessage">
            <slot name="pending" />
        </div>
        <div v-else class="query-content">
            <slot />
        </div>
    </div>
</template>

<script setup lang="ts">
defineProps<{
    isLoading: boolean;
    error: Error | undefined;
    loadingMessage: string;
    errorMessage: string;
}>();
</script>

<style scoped>
.query-state-switcher {
    display: grid;
    gap: 1rem;
    min-width: 0;
}

.query-content {
    min-width: 0;
}

.query-error {
    color: var(--q-negative);
    overflow-wrap: anywhere;
}
</style>
