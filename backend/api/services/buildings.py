from __future__ import annotations

import builtins
from typing import Literal
from uuid import UUID

from sqlalchemy import or_
from sqlalchemy.dialects.postgresql import insert
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from api.models.building import (
    Building,
    BuildingCreate,
    BuildingListItemRead,
    BuildingLocationRead,
    BuildingRead,
    BuildingUpdate,
)
from api.models.pagination import Page
from api.models.reconstruction import Reconstruction, ReconstructionStatus
from api.models.user import utc_now
from api.services.reconstructions import ReconstructionService

SortOrder = Literal["asc", "desc"]
ReconstructionStatusFilter = Literal["processing", "idle"]

ACTIVE_RECONSTRUCTION_STATUSES = (
    ReconstructionStatus.WAITING_FOR_UPLOAD,
    ReconstructionStatus.PREPARING,
    ReconstructionStatus.SCHEDULED,
    ReconstructionStatus.RUNNING,
    ReconstructionStatus.CANCELLING,
)


class BuildingNotFoundError(Exception):
    pass


class BuildingDeletedError(Exception):
    pass


class BuildingService:
    """Create, query, update, and delete user-owned building rows."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, building_id: UUID, *, user_id: UUID) -> Building | None:
        result = await self._session.exec(
            select(Building).where(
                Building.id == building_id,
                Building.user_id == user_id,
                col(Building.deleted_at).is_(None),
            )
        )
        return result.first()

    async def list(
        self,
        *,
        user_id: UUID,
        offset: int = 0,
        limit: int = 100,
        sort_order: SortOrder = "desc",
        reconstruction_status: ReconstructionStatusFilter | None = None,
        search: str | None = None,
    ) -> Page[BuildingListItemRead]:
        if offset < 0:
            raise ValueError("offset must be non-negative")
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        if sort_order not in ("asc", "desc"):
            raise ValueError("sort_order must be asc or desc")
        if reconstruction_status not in (None, "processing", "idle"):
            raise ValueError("reconstruction_status must be processing or idle")

        ordering = (
            (col(Building.created_at).asc(), col(Building.id).asc())
            if sort_order == "asc"
            else (col(Building.created_at).desc(), col(Building.id).desc())
        )

        latest_reconstruction_id = (
            select(Reconstruction.id)
            .where(
                Reconstruction.building_id == Building.id,
                col(Reconstruction.deleted_at).is_(None),
            )
            .order_by(
                col(Reconstruction.created_at).desc(), col(Reconstruction.id).desc()
            )
            .limit(1)
            .correlate(Building)
            .scalar_subquery()
        )
        statement = (
            select(Building, Reconstruction)
            .outerjoin(
                Reconstruction, col(Reconstruction.id) == latest_reconstruction_id
            )
            .where(Building.user_id == user_id, col(Building.deleted_at).is_(None))
        )
        if reconstruction_status is not None:
            # Check every attempt, independently of the latest-attempt summary.
            active_attempt_exists = (
                select(Reconstruction.id)
                .where(
                    Reconstruction.building_id == Building.id,
                    col(Reconstruction.deleted_at).is_(None),
                    col(Reconstruction.status).in_(ACTIVE_RECONSTRUCTION_STATUSES),
                )
                .correlate(Building)
                .exists()
            )
            statement = statement.where(
                active_attempt_exists
                if reconstruction_status == "processing"
                else ~active_attempt_exists
            )

        term = (search or "").strip()
        if term:
            statement = statement.where(
                col(Building.name).icontains(term, autoescape=True)
            )

        total = (
            await self._session.exec(
                select(func.count()).select_from(statement.subquery())
            )
        ).one()
        result = await self._session.exec(
            statement.order_by(*ordering).offset(offset).limit(limit)
        )
        return Page(
            items=[
                BuildingRead.model_validate(building).to_list_item(reconstruction)
                for building, reconstruction in result.all()
            ],
            total=total,
        )

    async def list_locations(
        self, *, user_id: UUID
    ) -> builtins.list[BuildingLocationRead]:
        result = await self._session.exec(
            select(Building.id, Building.name, Building.latitude, Building.longitude)
            .where(
                Building.user_id == user_id,
                col(Building.deleted_at).is_(None),
                col(Building.latitude).is_not(None),
                col(Building.longitude).is_not(None),
            )
            .order_by(col(Building.id))
        )
        return [
            BuildingLocationRead.model_validate(row._mapping) for row in result.all()
        ]

    async def create(
        self,
        *,
        user_id: UUID,
        payload: BuildingCreate,
    ) -> Building:
        building = await self.add(user_id=user_id, payload=payload)
        await self._commit_and_refresh(building)
        return building

    async def add(
        self,
        *,
        user_id: UUID,
        payload: BuildingCreate,
    ) -> Building:
        """Add a building to the caller's transaction without committing."""

        building = Building(user_id=user_id, **payload.model_dump())
        self._session.add(building)
        await self._session.flush()
        return building

    async def upsert(
        self,
        building_id: UUID,
        *,
        user_id: UUID,
        payload: BuildingCreate,
    ) -> Building:
        values = payload.model_dump()
        now = utc_now()
        statement = insert(Building).values(
            id=building_id,
            user_id=user_id,
            created_at=now,
            updated_at=now,
            **values,
        )
        editable = {name: statement.excluded[name] for name in values}
        changed = or_(
            *(
                value.is_distinct_from(getattr(Building, name))
                for name, value in editable.items()
            )
        )
        upsert = statement.on_conflict_do_update(
            index_elements=[col(Building.id)],
            set_={**editable, "updated_at": statement.excluded.updated_at},
            where=(
                (col(Building.user_id) == user_id)
                & col(Building.deleted_at).is_(None)
                & changed
            ),
        ).returning(Building)

        try:
            result = await self._session.exec(
                upsert,
                execution_options={"populate_existing": True},
            )
            building: Building | None = result.scalars().one_or_none()
            if building is None:
                building = await self._lock_owned(
                    building_id,
                    user_id=user_id,
                    include_deleted=True,
                )
                if building is None:
                    raise BuildingNotFoundError("Building not found")
                if building.deleted_at is not None:
                    raise BuildingDeletedError("Building has been deleted")

            await self._session.commit()
            return building
        except BaseException:
            await self._session.rollback()
            raise

    async def update(
        self,
        building: Building,
        payload: BuildingUpdate,
    ) -> Building:
        try:
            current = await self._lock_owned(building.id, user_id=building.user_id)
            if current is None:
                raise BuildingNotFoundError("Building not found")

            if current.apply_update(payload):
                current.updated_at = utc_now()
                await self._session.flush()
                await self._session.refresh(current)

            await self._session.commit()
            return current
        except BaseException:
            await self._session.rollback()
            raise

    async def soft_delete(self, building_id: UUID, *, user_id: UUID) -> None:
        try:
            building = await self._lock_owned(
                building_id,
                user_id=user_id,
                include_deleted=True,
            )
            if building is None:
                raise BuildingNotFoundError("Building not found")

            if building.deleted_at is None:
                deleted_at = utc_now()
                reconstructions = ReconstructionService(self._session)
                for reconstruction in await self._lock_reconstructions(building.id):
                    await reconstructions._soft_delete_locked(
                        reconstruction,
                        deleted_at=deleted_at,
                    )
                building.deleted_at = deleted_at
                building.updated_at = deleted_at

            await self._session.commit()
        except BaseException:
            await self._session.rollback()
            raise

    async def delete(self, building: Building) -> None:
        # Reconstruct rows cascade-delete with the building, but their workflow
        # runs and artifact files must be cleaned up first to avoid leaks.
        try:
            current = await self._lock_owned(
                building.id,
                user_id=building.user_id,
                include_deleted=True,
            )
            if current is None:
                await self._session.commit()
                return
            reconstruction_service = ReconstructionService(self._session)
            for reconstruction in await self._lock_reconstructions(
                current.id, include_deleted=True
            ):
                await reconstruction_service._delete_locked(reconstruction)
            await self._session.delete(current)
            await self._session.commit()
        except BaseException:
            await self._session.rollback()
            raise

    async def _lock_owned(
        self,
        building_id: UUID,
        *,
        user_id: UUID,
        include_deleted: bool = False,
    ) -> Building | None:
        query = select(Building).where(
            Building.id == building_id,
            Building.user_id == user_id,
        )
        if not include_deleted:
            query = query.where(col(Building.deleted_at).is_(None))
        return await self._session.scalar(
            query.with_for_update().execution_options(populate_existing=True)
        )

    async def _lock_reconstructions(
        self,
        building_id: UUID,
        *,
        include_deleted: bool = False,
    ) -> builtins.list[Reconstruction]:
        query = select(Reconstruction).where(Reconstruction.building_id == building_id)
        if not include_deleted:
            query = query.where(col(Reconstruction.deleted_at).is_(None))
        result = await self._session.exec(
            query.order_by(col(Reconstruction.id))
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return list(result.all())

    async def _commit_and_refresh(self, building: Building) -> None:
        try:
            await self._session.commit()
        except BaseException:
            await self._session.rollback()
            raise
        await self._session.refresh(building)
