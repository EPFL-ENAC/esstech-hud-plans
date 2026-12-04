import { useQuery } from '@powersync/vue';
import { computed, toValue, type MaybeRefOrGetter } from 'vue';
import type { UserUpload } from 'src/lib/uploads';

interface UploadsQuery {
    limit: number;
    offset: number;
}

type UploadPageRow = { total: number } & ({ id: null } | UserUpload);

const UPLOADS_PAGE_SQL = `
    WITH page AS (
        SELECT id, user_id, name, description, filename, size_bytes,
               uploaded_bytes, status, created_at, uploaded_at
        FROM user_uploads
        ORDER BY created_at DESC, id DESC
        LIMIT ? OFFSET ?
    ), totals AS (
        SELECT count(*) AS total FROM user_uploads
    )
    SELECT totals.total, page.*
    FROM totals LEFT JOIN page ON TRUE
    ORDER BY page.created_at DESC, page.id DESC
`;

export function useSyncedUploads(options: MaybeRefOrGetter<UploadsQuery>) {
    const parameters = computed(() => {
        const { limit, offset } = toValue(options);
        return [limit, offset];
    });
    const { data, isLoading, error } = useQuery<UploadPageRow>(UPLOADS_PAGE_SQL, parameters, {
        streams: [{ name: 'owned_uploads', waitForStream: true }],
    });

    const uploads = computed<UserUpload[]>(() =>
        data.value.flatMap((row) => {
            if (row.id === null) return [];
            const { total: _total, ...upload } = row;
            return [upload];
        }),
    );
    const total = computed(() => data.value[0]?.total ?? 0);

    return { uploads, total, isLoading, error };
}
