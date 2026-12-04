<template>
    <q-page class="bg-white text-dark q-pa-md q-pb-xl" style="padding-top: 64px">
        <page-header :back="false" :title="t('navigation.more')" />

        <q-list>
            <q-card flat bordered class="link-card">
                <q-item clickable v-ripple :to="{ name: 'app-uploads' }">
                    <q-item-section>
                        <q-item-label class="text-subtitle1 text-weight-medium">
                            {{ t('uploads.title') }}
                        </q-item-label>
                    </q-item-section>
                    <q-item-section side>
                        <q-icon name="chevron_right" size="20px" color="dark" aria-hidden="true" />
                    </q-item-section>
                </q-item>
            </q-card>
        </q-list>
    </q-page>
</template>

<script setup lang="ts">
import { useI18n } from 'vue-i18n';
import PageHeader from 'src/components/PageHeader.vue';

const { t } = useI18n();
</script>
