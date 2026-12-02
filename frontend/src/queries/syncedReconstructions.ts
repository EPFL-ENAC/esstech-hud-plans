import { useQuery } from '@powersync/vue';
import { computed, toValue, type MaybeRefOrGetter } from 'vue';
import type { ReconstructionListItem } from 'src/lib/buildings';

interface ReconstructionsQuery {
    buildingId: string;
    limit: number;
    offset: number;
}

type ReconstructionPageRow = { total: number } & ({ id: null } | ReconstructionListItem);

const RECONSTRUCTIONS_PAGE_SQL = `
    WITH attempts AS (
        SELECT id, created_at, status, progress, splat_path
        FROM reconstructions
        WHERE building_id = ? AND deleted_at IS NULL
    ), page AS (
        SELECT *
        FROM attempts
        ORDER BY created_at DESC, id DESC
        LIMIT ? OFFSET ?
    ), totals AS (
        SELECT count(*) AS total FROM attempts
    )
    SELECT totals.total, page.*
    FROM totals LEFT JOIN page ON TRUE
    ORDER BY page.created_at DESC, page.id DESC
`;

export function useSyncedReconstructions(options: MaybeRefOrGetter<ReconstructionsQuery>) {
    const parameters = computed(() => {
        const { buildingId, limit, offset } = toValue(options);
        return [buildingId, limit, offset];
    });

    const { data, isLoading, error } = useQuery<ReconstructionPageRow>(
        RECONSTRUCTIONS_PAGE_SQL,
        parameters,
        { streams: [{ name: 'owned_buildings', waitForStream: true }] },
    );
    const reconstructions = computed<ReconstructionListItem[]>(() =>
        data.value.flatMap((row) => {
            if (row.id === null) return [];
            const { total: _total, ...reconstruction } = row;
            return [reconstruction];
        }),
    );
    const total = computed(() => data.value[0]?.total ?? 0);

    return { reconstructions, total, isLoading, error };
}
