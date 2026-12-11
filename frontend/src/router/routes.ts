import type { RouteRecordRaw } from 'vue-router';
import LoginPage from 'pages/LoginPage.vue';

const powerSyncLibrary = () => import('pages/PowerSyncLibraryPage.vue');
const powerSyncMore = () => import('pages/PowerSyncMorePage.vue');

const routes: RouteRecordRaw[] = [
    {
        path: '/',
        component: () => import('layouts/MainLayout.vue'),
        children: [
            {
                path: '',
                redirect: '/home',
            },
            // Tab pages render in the main (default) view.
            {
                path: 'home',
                name: 'home',
                meta: { tab: true },
                component: () => import('pages/HomePage.vue'),
            },
            {
                path: 'library',
                name: 'library',
                meta: { tab: true },
                component: () => import('pages/LibraryPage.vue'),
            },
            {
                path: 'more',
                name: 'more',
                meta: { tab: true },
                component: () => import('pages/MorePage.vue'),
            },
            {
                path: 'uploads',
                name: 'uploads',
                component: () => import('pages/UploadsPage.vue'),
            },
            {
                path: 'uploads/new',
                name: 'new-upload',
                component: () => import('pages/NewUploadPage.vue'),
            },
            {
                path: 'reconstructions/from-upload',
                name: 'reconstruction-upload-picker',
                component: () => import('pages/ReconstructionUploadPickerPage.vue'),
            },
            {
                path: 'reconstructions/from-upload/local/:localUploadId',
                name: 'reconstruction-from-local-upload',
                component: () => import('pages/ReconstructionFromUploadPage.vue'),
                props: ({ params }) => ({
                    uploadReference: { localUploadId: String(params.localUploadId) },
                }),
            },
            {
                path: 'reconstructions/from-upload/remote/:remoteUploadId',
                name: 'reconstruction-from-remote-upload',
                component: () => import('pages/ReconstructionFromUploadPage.vue'),
                props: ({ params }) => ({
                    uploadReference: { uploadId: String(params.remoteUploadId) },
                }),
            },
            {
                path: 'more/tasks',
                name: 'network-dependent-tasks',
                meta: { drawer: true },
                components: {
                    default: () => import('components/BackgroundPage.vue'),
                    detail: () => import('pages/NetworkDependentTasksPage.vue'),
                },
            },
            {
                path: 'more/settings',
                name: 'settings',
                meta: { drawer: true },
                components: {
                    default: () => import('components/BackgroundPage.vue'),
                    detail: () => import('pages/SettingsPage.vue'),
                },
            },
            {
                path: 'more/help',
                name: 'help',
                meta: { drawer: true },
                components: {
                    default: () => import('components/BackgroundPage.vue'),
                    detail: () => import('pages/HelpPage.vue'),
                },
            },
            {
                path: 'more/terms',
                name: 'terms',
                meta: { drawer: true },
                components: {
                    default: () => import('components/BackgroundPage.vue'),
                    detail: () => import('pages/TermsDetailPage.vue'),
                },
            },

            // Detail pages open in the right drawer. BackgroundPage renders
            // the selected tab page beneath it (Library after Capture).
            // They live outside /library so a building is not a "child" of the
            // Library page.
            {
                path: 'building/:id',
                meta: { drawer: true },
                components: {
                    default: () => import('components/BackgroundPage.vue'),
                    detail: () => import('pages/BuildingPage.vue'),
                },
            },
            {
                path: 'building/:buildingId/reconstruction/:reconstructionId/3d-plan',
                name: 'reconstruction-3d-plan',
                meta: { drawer: true },
                components: {
                    default: () => import('components/BackgroundPage.vue'),
                    detail: () => import('pages/ReconstructionPlanPage.vue'),
                },
                props: {
                    detail: ({ params }) => ({
                        buildingId: String(params.buildingId),
                        reconstructionId: String(params.reconstructionId),
                    }),
                },
            },
            {
                path: 'building/:id/plan/2d',
                meta: { drawer: true },
                components: {
                    default: () => import('components/BackgroundPage.vue'),
                    detail: () => import('pages/Plan2DPage.vue'),
                },
                props: {
                    detail: ({ params, query }) => ({
                        buildingId: String(params.id),
                        reconstructionId:
                            typeof query.reconstruction === 'string' ? query.reconstruction : '',
                    }),
                },
            },
            {
                path: 'building/:id/plan/3d',
                meta: { drawer: true },
                components: {
                    default: () => import('components/BackgroundPage.vue'),
                    detail: () => import('pages/Plan3DPage.vue'),
                },
            },
            {
                path: 'building/:id/data',
                meta: { drawer: true },
                components: {
                    default: () => import('components/BackgroundPage.vue'),
                    detail: () => import('pages/BuildingDataPage.vue'),
                },
            },
            {
                path: 'capture/processing/:id',
                meta: { drawer: true },
                components: {
                    default: () => import('components/BackgroundPage.vue'),
                    detail: () => import('pages/ProcessingPage.vue'),
                },
            },
        ],
    },

    {
        path: '/app',
        component: () => import('layouts/PowerSyncLayout.vue'),
        children: [
            {
                path: '',
                name: 'app-home',
                component: () => import('pages/PowerSyncHomePage.vue'),
                meta: { appTab: 'app-home' },
            },
            {
                path: 'library',
                name: 'app-library',
                component: powerSyncLibrary,
                meta: { appTab: 'app-library' },
            },
            {
                path: 'library/map',
                name: 'app-library-map',
                component: powerSyncLibrary,
                meta: { appTab: 'app-library' },
            },
            {
                path: 'building/:id',
                name: 'app-building',
                components: {
                    default: powerSyncLibrary,
                    detail: () => import('pages/PowerSyncBuildingPage.vue'),
                },
                props: { detail: true },
                meta: { appTab: 'app-library', drawer: true },
            },
            {
                path: 'building/:id/data',
                name: 'app-building-edit',
                components: {
                    default: powerSyncLibrary,
                    detail: () => import('pages/PowerSyncBuildingDataPage.vue'),
                },
                props: { detail: true },
                meta: { appTab: 'app-library', drawer: true },
            },
            {
                path: 'building/:id/reconstruction/:reconstructionId/processing',
                name: 'app-building-processing',
                components: {
                    default: powerSyncLibrary,
                    detail: () => import('pages/PowerSyncProcessingPage.vue'),
                },
                props: {
                    detail: ({ params }) => ({
                        buildingId: String(params.id),
                        reconstructionId: String(params.reconstructionId),
                    }),
                },
                meta: { appTab: 'app-library', drawer: true },
            },
            {
                path: 'building/:id/reconstruction/:reconstructionId/plan/2d',
                name: 'app-building-plan-2d',
                components: {
                    default: powerSyncLibrary,
                    detail: () => import('pages/Plan2DPage.vue'),
                },
                props: {
                    detail: ({ params }) => ({
                        buildingId: String(params.id),
                        reconstructionId: String(params.reconstructionId),
                        backFallback: {
                            name: 'app-building',
                            params: { id: String(params.id) },
                        },
                    }),
                },
                meta: { appTab: 'app-library', drawer: true },
            },
            {
                path: 'building/:id/reconstruction/:reconstructionId/plan/3d',
                name: 'app-building-plan-3d',
                components: {
                    default: powerSyncLibrary,
                    detail: () => import('pages/ReconstructionPlanPage.vue'),
                },
                props: {
                    detail: ({ params }) => ({
                        buildingId: String(params.id),
                        reconstructionId: String(params.reconstructionId),
                        backFallback: {
                            name: 'app-building',
                            params: { id: String(params.id) },
                        },
                    }),
                },
                meta: { appTab: 'app-library', drawer: true },
            },
            {
                path: 'capture',
                name: 'app-capture',
                component: () => import('pages/PowerSyncCapturePage.vue'),
                meta: { appTab: 'app-capture' },
            },
            {
                path: 'capture/record',
                name: 'app-capture-record',
                component: async () => {
                    // TODO: take decision about this
                    // Load the form before recording in case the browser goes offline.
                    const [recorder] = await Promise.all([
                        import('pages/PowerSyncRecordUploadPage.vue'),
                        import('pages/PowerSyncCaptureUploadPage.vue'),
                    ]);
                    return recorder.default;
                },
                props: { forReconstruction: true },
                meta: { fullscreen: true },
            },
            {
                path: 'capture/:uploadId',
                name: 'app-capture-upload',
                component: () => import('pages/PowerSyncCaptureUploadPage.vue'),
                props: true,
                meta: { appTab: 'app-capture' },
            },
            {
                path: 'more',
                name: 'app-more',
                component: powerSyncMore,
                meta: { appTab: 'app-more' },
            },
            {
                path: 'more/settings',
                name: 'app-settings',
                components: {
                    default: powerSyncMore,
                    detail: () => import('pages/SettingsPage.vue'),
                },
                props: { detail: { backFallback: { name: 'app-more' } } },
                meta: { appTab: 'app-more', drawer: true },
            },
            {
                path: 'more/help',
                name: 'app-help',
                components: {
                    default: powerSyncMore,
                    detail: () => import('pages/HelpPage.vue'),
                },
                props: { detail: { backFallback: { name: 'app-more' } } },
                meta: { appTab: 'app-more', drawer: true },
            },
            {
                path: 'more/terms',
                name: 'app-terms',
                components: {
                    default: powerSyncMore,
                    detail: () => import('pages/TermsDetailPage.vue'),
                },
                props: { detail: { backFallback: { name: 'app-more' } } },
                meta: { appTab: 'app-more', drawer: true },
            },
            {
                path: 'uploads',
                name: 'app-uploads',
                component: () => import('pages/PowerSyncUploadsPage.vue'),
                meta: { appTab: 'app-more' },
            },
            {
                path: 'uploads/record',
                name: 'app-record-upload',
                component: () => import('pages/PowerSyncRecordUploadPage.vue'),
                meta: { fullscreen: true },
            },
            {
                path: 'status',
                name: 'power-sync-status',
                component: () => import('pages/PowerSyncStatusPage.vue'),
            },
        ],
    },

    // Full-screen camera capture page. The page component owns its layout so
    // the main navigation drawer and footer do not affect it.
    {
        path: '/reconstructions/from-upload/record',
        name: 'record-reconstruction-upload',
        component: () => import('pages/RecordReconstructionUploadPage.vue'),
    },
    {
        path: '/uploads/record',
        name: 'record-upload',
        component: () => import('pages/RecordUploadPage.vue'),
    },

    // Auth routes, outside the main layout (no header/drawer)
    {
        path: '/login',
        // The PowerSync session can end while the app is offline.
        component: LoginPage,
    },
    {
        path: '/callback',
        component: () => import('pages/CallbackPage.vue'),
    },

    // Terms acceptance screen, outside the main layout (own full-screen page)
    {
        path: '/terms',
        component: () => import('pages/TermsPage.vue'),
    },

    // Always leave this as last one,
    // but you can also remove it
    {
        path: '/:catchAll(.*)*',
        component: () => import('pages/ErrorNotFound.vue'),
    },
];

export default routes;
