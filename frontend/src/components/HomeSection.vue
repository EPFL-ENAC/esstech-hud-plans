<template>
    <section class="q-pt-md q-mb-lg">
        <h2 class="text-h6 text-weight-bold q-mb-md q-px-md">{{ title }}</h2>
        <slot />
    </section>
</template>

<script setup lang="ts">
defineProps<{ title: string }>();
</script>
