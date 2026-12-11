<template>
    <q-page class="bg-white text-dark q-pa-md q-pb-xl" style="padding-top: 64px">
        <page-header :back="false" :title="t('navigation.more')" />

        <section v-if="account.profile" class="account" aria-labelledby="account-heading">
            <h2 id="account-heading" class="account-heading">{{ t('more.account') }}</h2>

            <div class="account-identity">
                <q-icon name="person" size="64px" aria-hidden="true" />
                <div class="account-content">
                    <p class="account-name">{{ account.profile.name ?? t('more.notProvided') }}</p>
                    <div class="account-details">
                        <span>{{ account.profile.username ?? t('more.notProvided') }}</span>
                        <span class="account-divider" aria-hidden="true">|</span>
                        <span>{{ account.profile.email ?? t('more.notProvided') }}</span>
                    </div>
                </div>
            </div>
        </section>

        <q-list class="more-links">
            <more-link :label="t('uploads.title')" :to="{ name: 'app-uploads' }" />
            <more-link :label="t('more.settings')" :to="{ name: 'app-settings' }" />
            <more-link :label="t('more.help')" :to="{ name: 'app-help' }" />
            <more-link :label="t('terms.title')" :to="{ name: 'app-terms' }" />
            <q-card flat bordered role="listitem">
                <q-btn
                    flat
                    no-caps
                    align="between"
                    color="negative"
                    class="full-width text-subtitle1 text-weight-medium"
                    style="min-height: 48px"
                    :label="t('auth.logOut')"
                    :disable="isDeleting"
                    @click="logout"
                >
                    <q-icon name="logout" size="20px" aria-hidden="true" />
                </q-btn>
            </q-card>
            <q-card flat bordered role="listitem">
                <q-btn
                    flat
                    no-caps
                    align="between"
                    color="negative"
                    class="full-width text-subtitle1 text-weight-medium"
                    style="min-height: 48px"
                    :label="t('more.deleteAllData')"
                    :loading="isDeleting"
                    @click="handleDeleteAllData"
                >
                    <q-icon name="delete_forever" size="20px" aria-hidden="true" />
                </q-btn>
            </q-card>
        </q-list>
    </q-page>
</template>

<script setup lang="ts">
import { useQuasar } from 'quasar';
import { useI18n } from 'vue-i18n';
import MoreLink from 'src/components/MoreLink.vue';
import PageHeader from 'src/components/PageHeader.vue';
import { logout } from 'src/lib/auth';
import { useDeleteAllDataMutation } from 'src/mutations/userData';
import { useAccountStore } from 'src/stores/account';

const { t } = useI18n();
const $q = useQuasar();
const account = useAccountStore();
const { isLoading: isDeleting, mutateAsync: deleteMyData } = useDeleteAllDataMutation();

function handleDeleteAllData(): void {
    const keyword = t('more.deleteAllDataKeyword');

    $q.dialog({
        title: t('more.deleteAllDataTitle'),
        message: t('more.deleteAllDataWarning', { keyword }),
        prompt: {
            model: '',
            type: 'text',
            isValid: (value: string) => value.trim().toUpperCase() === keyword,
        },
        cancel: { label: t('common.cancel'), flat: true, noCaps: true },
        ok: { label: t('more.deleteAllDataConfirm'), color: 'negative', noCaps: true },
    }).onOk(() => {
        void confirmDeleteAllData();
    });
}

async function confirmDeleteAllData(): Promise<void> {
    if (isDeleting.value) return;

    try {
        await deleteMyData();
        $q.notify({ type: 'positive', message: t('more.deleteAllDataDoneTitle') });
    } catch {
        $q.notify({ type: 'negative', message: t('more.deleteAllDataFailed') });
    }
}
</script>

<style scoped>
.more-links {
    display: grid;
    gap: 1rem;
}

.account {
    display: grid;
    gap: 1rem;
    margin-bottom: 1rem;
    padding: 1rem;
    border: 1px solid rgba(0, 0, 0, 0.12);
    border-radius: 4px;
}

.account-heading,
.account-name {
    margin: 0;
    font-size: 1rem;
    font-weight: 500;
    line-height: 1.5;
}

.account-identity {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr);
    gap: 0.75rem;
    user-select: text;
    overflow-wrap: anywhere;
}

.account-content {
    display: grid;
    min-width: 0;
}

.account-details {
    display: flex;
    gap: 0.5rem;
    color: #616161;
}

@media (max-width: 599px) {
    .account-details {
        flex-direction: column;
    }

    .account-divider {
        display: none;
    }
}
</style>
