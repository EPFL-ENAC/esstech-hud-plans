import { useQuery } from '@powersync/vue';
import { computed, toValue, type MaybeRefOrGetter } from 'vue';
import {
    ACTIVE_RECONSTRUCTION_STATUSES,
    type Building,
    type BuildingListItem,
    type BuildingLocation,
    type ReconstructionStatus,
    type ReconstructionStatusFilter,
} from 'src/lib/buildings';

interface BuildingsQuery {
    searchTerm: string;
    limit: number;
    offset: number;
    reconstructionStatus: ReconstructionStatusFilter | null;
}

type BuildingPageRow = { total: number } & (
    | { id: null }
    | (Building &
          (
              | { latest_id: null; latest_status: null; latest_progress: null }
              | { latest_id: string; latest_status: ReconstructionStatus; latest_progress: number }
          ))
);

// Keep the total and the page in one snapshot. The left join preserves the total
// even when a deletion puts the selected page past the end of the result set.
const BUILDINGS_PAGE_SQL = `
    WITH matches AS (
        SELECT id, user_id, name, address, latitude, longitude, created_at, updated_at
        FROM buildings AS b
        WHERE b.deleted_at IS NULL AND instr(b.search_name, ?) > 0
          AND (
              ? IS NULL
              OR EXISTS (
                  SELECT 1
                  FROM reconstructions AS attempt
                  WHERE attempt.building_id = b.id
                    AND attempt.deleted_at IS NULL
                    AND attempt.status IN (${ACTIVE_RECONSTRUCTION_STATUSES.map(() => '?').join(', ')})
              ) = (? = 'processing')
          )
    ), page AS (
        SELECT *
        FROM matches
        ORDER BY created_at DESC, id DESC
        LIMIT ? OFFSET ?
    ), totals AS (
        SELECT count(*) AS total FROM matches
    )
    SELECT totals.total, page.*,
           r.id AS latest_id, r.status AS latest_status, r.progress AS latest_progress
    FROM totals
    LEFT JOIN page ON TRUE
    LEFT JOIN reconstructions AS r ON r.id = (
        SELECT id
        FROM reconstructions
        WHERE building_id = page.id AND deleted_at IS NULL
        ORDER BY created_at DESC, id DESC
        LIMIT 1
    )
    ORDER BY page.created_at DESC, page.id DESC
`;

export function useSyncedBuildings(options: MaybeRefOrGetter<BuildingsQuery>) {
    const parameters = computed(() => {
        const { searchTerm, reconstructionStatus, limit, offset } = toValue(options);
        return [
            searchTerm,
            reconstructionStatus,
            ...ACTIVE_RECONSTRUCTION_STATUSES,
            reconstructionStatus,
            limit,
            offset,
        ];
    });

    const { data, isLoading, error } = useQuery<BuildingPageRow>(BUILDINGS_PAGE_SQL, parameters, {
        streams: [{ name: 'owned_buildings', waitForStream: true }],
    });

    const buildings = computed<BuildingListItem[]>(() =>
        data.value.flatMap((row) => {
            if (row.id === null) return [];

            const { total: _total, latest_id, latest_status, latest_progress, ...building } = row;
            return [
                {
                    ...building,
                    latest_reconstruction:
                        latest_id === null
                            ? null
                            : { id: latest_id, status: latest_status, progress: latest_progress },
                },
            ];
        }),
    );
    const total = computed(() => data.value[0]?.total ?? 0);

    return { buildings, total, isLoading, error };
}

export function useSyncedBuildingOptions() {
    return useQuery<Pick<Building, 'id' | 'name'>>(
        `SELECT id, name
         FROM buildings
         WHERE deleted_at IS NULL
         ORDER BY created_at DESC, id DESC`,
        [],
        { streams: [{ name: 'owned_buildings', waitForStream: true }] },
    );
}

export function useSyncedBuildingLocations() {
    return useQuery<BuildingLocation>(
        `SELECT id, name, latitude, longitude
         FROM buildings
         WHERE deleted_at IS NULL
           AND latitude BETWEEN -90 AND 90
           AND longitude BETWEEN -180 AND 180
         ORDER BY id`,
        [],
        { streams: [{ name: 'owned_buildings', waitForStream: true }] },
    );
}

export function useSyncedBuilding(id: MaybeRefOrGetter<string>) {
    const { data, isLoading, error } = useQuery<Building>(
        `SELECT id, user_id, name, address, latitude, longitude, created_at, updated_at
         FROM buildings
         WHERE id = ? AND deleted_at IS NULL`,
        computed(() => [toValue(id)]),
        { streams: [{ name: 'owned_buildings', waitForStream: true }] },
    );
    const building = computed(() => data.value.find((row) => row.id === toValue(id)));

    return { building, isLoading, error };
}
