import { defineStore } from 'pinia';
import { computed, onScopeDispose, shallowRef } from 'vue';
import {
    getAccountProfile,
    isAuthenticated,
    subscribeAuthChanges,
    type AccountProfile,
} from 'src/lib/auth';

export const useAccountStore = defineStore('account', () => {
    const currentProfile = shallowRef(readProfile());

    function readProfile(): AccountProfile | null {
        return isAuthenticated() ? getAccountProfile() : null;
    }

    function refreshProfile() {
        currentProfile.value = readProfile();
    }

    const unsubscribe = subscribeAuthChanges(refreshProfile);

    onScopeDispose(() => {
        unsubscribe();
    });

    return { profile: computed(() => currentProfile.value) };
});
