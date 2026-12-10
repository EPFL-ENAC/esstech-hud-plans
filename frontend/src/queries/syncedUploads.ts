import { useQuery } from '@powersync/vue';
import { computed, toValue, type MaybeRefOrGetter } from 'vue';
import type { UploadStatus, UserUpload } from 'src/lib/uploads';

interface UploadPagination {
    limit: number;
    offset: number;
}

export type UploadListEntry = Omit<UserUpload, 'user_id' | 'status'> & {
    status: UploadStatus | 'queued';
};

type UploadPageRow = { total: number } & ({ id: null } | UploadListEntry);

const MERGED_UPLOAD_COLUMNS = `
    COALESCE(remote.id, queued.id) AS id,
    COALESCE(remote.filename, queued.filename) AS filename,
    COALESCE(remote.size_bytes, queued.size_bytes) AS size_bytes,
    COALESCE(remote.created_at, queued.created_at) AS created_at,
    COALESCE(remote.name, '') AS name,
    COALESCE(remote.description, '') AS description,
    COALESCE(remote.uploaded_bytes, 0) AS uploaded_bytes,
    COALESCE(remote.status, 'queued') AS status,
    remote.uploaded_at AS uploaded_at
`;

const ALL_UPLOADS_SQL = `
    WITH merged AS (
        SELECT ${MERGED_UPLOAD_COLUMNS}
        FROM scheduled_uploads AS queued
        FULL OUTER JOIN user_uploads AS remote ON remote.id = queued.id
    ), page AS (
        SELECT * FROM merged
        ORDER BY julianday(created_at) DESC, id DESC
        LIMIT ? OFFSET ?
    ), totals AS (
        SELECT count(*) AS total FROM merged
    )
    SELECT totals.total, page.*
    FROM totals LEFT JOIN page ON TRUE
    ORDER BY julianday(page.created_at) DESC, page.id DESC
`;

const UPLOAD_BY_ID_SQL = `
    SELECT ${MERGED_UPLOAD_COLUMNS}
    FROM (SELECT ? AS id) AS requested
    LEFT JOIN scheduled_uploads AS queued ON queued.id = requested.id
    LEFT JOIN user_uploads AS remote ON remote.id = requested.id
    WHERE queued.id IS NOT NULL OR remote.id IS NOT NULL
`;

export function useAllUploads(pagination?: MaybeRefOrGetter<UploadPagination>) {
    const parameters = computed(() => {
        const { limit, offset } = toValue(pagination) ?? { limit: -1, offset: 0 };
        return [limit, offset];
    });
    const { data, isLoading, error } = useQuery<UploadPageRow>(ALL_UPLOADS_SQL, parameters);
    const uploads = computed<UploadListEntry[]>(() =>
        data.value.flatMap((row) => {
            if (row.id === null) return [];
            const { total: _total, ...upload } = row;
            return [upload];
        }),
    );
    const total = computed(() => data.value[0]?.total ?? 0);

    return { uploads, total, isLoading, error };
}

export function useUpload(uploadId: MaybeRefOrGetter<string>) {
    const parameters = computed(() => [toValue(uploadId)]);
    const { data, isLoading, error } = useQuery<UploadListEntry>(UPLOAD_BY_ID_SQL, parameters);
    const upload = computed(() => data.value.find((row) => row.id === toValue(uploadId)));

    return { upload, isLoading, error };
}
