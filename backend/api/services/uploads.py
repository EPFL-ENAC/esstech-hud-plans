from __future__ import annotations

import builtins
import logging
from datetime import datetime
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError
from sqlmodel import col, func, select, update
from sqlmodel.ext.asyncio.session import AsyncSession
from starlette.concurrency import run_in_threadpool

from api.lib.tus import tus_file_path
from api.lib.upload_storage import (
    copy_completed_file,
    is_tus_upload_expired,
    remove_tus_files,
    upload_file_path,
    validate_completed_file,
)
from api.models.building import Building
from api.models.pagination import Page
from api.models.reconstruction import Reconstruction, ReconstructionStatus
from api.models.uploads import (
    UploadStatus,
    UserUploadCreate,
    UserUploads,
    UserUploadUpdate,
)
from api.models.user import utc_now
from api.services.reconstructions import ReconstructionService

SortOrder = Literal["asc", "desc"]
logger = logging.getLogger(__name__)


class UploadNotFoundError(Exception):
    pass


class UploadConflictError(Exception):
    pass


class UserUploadsService:
    """Manage user-owned upload metadata and completed-file persistence."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        *,
        user_id: UUID,
        payload: UserUploadCreate,
        filename: str,
        size_bytes: int,
        file_path: str,
        upload_id: UUID | None = None,
        reuse_existing: bool = True,
    ) -> UserUploads:
        upload = UserUploads(
            id=upload_id or uuid4(),
            user_id=user_id,
            filename=filename,
            size_bytes=size_bytes,
            file_path=file_path,
            **payload.model_dump(),
        )
        if upload_id is not None:
            existing = await self._session.get(UserUploads, upload_id)
            if existing is not None:
                return self._resolve_existing_upload(existing, upload, reuse_existing)

        self._session.add(upload)
        try:
            await self._commit_and_refresh(upload)
        except IntegrityError:
            # The commit helper rolled back. Another delivery may have inserted
            # the same ID after our initial lookup.
            if upload_id is None:
                raise
            existing = await self._session.get(UserUploads, upload_id)
            if existing is None:
                raise
            return self._resolve_existing_upload(existing, upload, reuse_existing)
        return upload

    def _resolve_existing_upload(
        self,
        existing: UserUploads,
        candidate: UserUploads,
        reuse_existing: bool,
    ) -> UserUploads:
        if not reuse_existing:
            raise UploadConflictError("Upload ID is already registered")
        for field_name in ("user_id", "filename", "size_bytes"):
            if getattr(existing, field_name) != getattr(candidate, field_name):
                raise UploadConflictError(
                    "Upload ID is already registered with different metadata"
                )
        if existing.deleted_at is not None:
            raise UploadConflictError("Upload ID has been deleted")
        return existing

    async def get(
        self,
        upload_id: UUID,
        *,
        user_id: UUID,
    ) -> UserUploads | None:
        result = await self._session.exec(
            select(UserUploads).where(
                UserUploads.id == upload_id,
                UserUploads.user_id == user_id,
                col(UserUploads.deleted_at).is_(None),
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
        status: UploadStatus | None = None,
    ) -> Page[UserUploads]:
        if offset < 0:
            raise ValueError("offset must be non-negative")
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        if sort_order not in ("asc", "desc"):
            raise ValueError("sort_order must be asc or desc")

        ordering = (
            (col(UserUploads.created_at).asc(), col(UserUploads.id).asc())
            if sort_order == "asc"
            else (col(UserUploads.created_at).desc(), col(UserUploads.id).desc())
        )
        query = select(UserUploads).where(
            UserUploads.user_id == user_id,
            col(UserUploads.deleted_at).is_(None),
        )
        if status is not None:
            query = query.where(UserUploads.status == status)
        total = (
            await self._session.exec(select(func.count()).select_from(query.subquery()))
        ).one()
        result = await self._session.exec(
            query.order_by(*ordering).offset(offset).limit(limit)
        )
        return Page(items=list(result.all()), total=total)

    async def update(
        self,
        upload: UserUploads,
        payload: UserUploadUpdate,
    ) -> UserUploads:
        try:
            current = await self._get_for_update(upload.id, user_id=upload.user_id)

            if current.apply_update(payload):
                await self._session.flush()
                await self._session.refresh(current)

            await self._session.commit()
            return current
        except BaseException:
            await self._session.rollback()
            raise

    async def update_progress(
        self,
        upload_id: UUID,
        *,
        uploaded_bytes: int,
    ) -> None:
        """Record increasing progress without racing upload completion."""

        try:
            upload = await self._get_for_update(upload_id)
            if not 0 <= uploaded_bytes <= upload.size_bytes:
                raise UploadConflictError("Upload progress is outside the file size")
            if (
                upload.status == UploadStatus.PENDING
                and uploaded_bytes > upload.uploaded_bytes
            ):
                upload.uploaded_bytes = uploaded_bytes
                self._session.add(upload)
            # Also release the row lock when the event did not advance progress.
            await self._session.commit()
        except BaseException:
            await self._session.rollback()
            raise

    async def complete(self, upload_id: UUID) -> UserUploads:
        """Persist completed bytes, then dispatch reconstructions awaiting them."""

        try:
            upload = await self._get_for_update(upload_id)
            if upload.status not in (UploadStatus.PENDING, UploadStatus.UPLOADED):
                raise UploadConflictError("Upload cannot be completed")

            destination = upload_file_path(upload.id, upload.filename).resolve()
            await run_in_threadpool(
                copy_completed_file,
                Path(upload.file_path),
                destination,
                upload.size_bytes,
            )

            upload.file_path = str(destination)
            upload.uploaded_bytes = upload.size_bytes
            upload.status = UploadStatus.UPLOADED
            if upload.uploaded_at is None:
                upload.uploaded_at = utc_now()
            user_id = upload.user_id
            self._session.add(upload)
            await self._session.flush()
            await self._session.refresh(upload)
            await self._session.commit()
        except BaseException:
            await self._session.rollback()
            raise

        # Never remove the recoverable staging copy before the DB commit.
        try:
            remove_tus_files(upload_id)
        except OSError:
            logger.exception("Could not remove staging files for upload %s", upload_id)

        await ReconstructionService(self._session).schedule_waiting_for_upload(
            upload_id,
            user_id=user_id,
        )
        return upload

    async def expire_abandoned_uploads(
        self,
        *,
        now: datetime,
        retention_days: int,
    ) -> builtins.list[UUID]:
        """Fail abandoned uploads and their waiting reconstructions before cleanup."""

        expired: list[UUID] = []
        try:
            result = await self._session.exec(
                select(UserUploads.id).where(
                    UserUploads.status == UploadStatus.PENDING,
                    col(UserUploads.deleted_at).is_(None),
                )
            )
            upload_ids = result.all()
            for upload_id in upload_ids:
                try:
                    upload = await self._get_for_update(upload_id)
                except UploadNotFoundError:
                    await self._session.commit()
                    continue
                if upload.status != UploadStatus.PENDING:
                    await self._session.commit()
                    continue
                is_expired = await run_in_threadpool(
                    is_tus_upload_expired,
                    Path(tus_file_path(upload_id)),
                    now=now,
                    retention_days=retention_days,
                    created_at=upload.created_at,
                )
                if not is_expired:
                    await self._session.commit()
                    continue

                upload.status = UploadStatus.FAILED
                self._session.add(upload)
                await self._session.exec(
                    update(Reconstruction)
                    .where(
                        Reconstruction.upload_id == upload_id,
                        col(Reconstruction.building_id).in_(
                            select(Building.id).where(
                                Building.user_id == upload.user_id
                            )
                        ),
                        Reconstruction.status
                        == ReconstructionStatus.WAITING_FOR_UPLOAD,
                        col(Reconstruction.deleted_at).is_(None),
                    )
                    .values(
                        status=ReconstructionStatus.FAILED,
                        error_message="Source upload expired",
                        updated_at=now,
                    )
                )
                await self._session.commit()
                expired.append(upload_id)
            return expired
        except BaseException:
            await self._session.rollback()
            raise

    async def get_completed(
        self,
        upload_id: UUID,
        *,
        user_id: UUID,
    ) -> UserUploads:
        upload = await self.get(upload_id, user_id=user_id)
        if upload is None:
            raise UploadNotFoundError("Upload not found")
        self.require_uploaded(upload)
        validate_completed_file(Path(upload.file_path), upload.size_bytes)
        return upload

    def require_uploaded(self, upload: UserUploads) -> None:
        if upload.status != UploadStatus.UPLOADED:
            raise UploadConflictError("Upload has not finished uploading")

    async def soft_delete(self, upload_id: UUID, *, user_id: UUID) -> None:
        try:
            upload = await self._get_for_update(
                upload_id,
                user_id=user_id,
                include_deleted=True,
            )
            if upload.deleted_at is None:
                await self._require_deletable(upload)
                upload.deleted_at = utc_now()
            await self._session.commit()
        except BaseException:
            await self._session.rollback()
            raise

    async def delete(self, upload_id: UUID) -> None:
        try:
            upload = await self._get_for_update(upload_id, include_deleted=True)
            if upload.deleted_at is None:
                await self._require_deletable(upload)

            owned_building_ids = select(Building.id).where(
                Building.user_id == upload.user_id
            )
            await self._session.exec(
                update(Reconstruction)
                .where(
                    Reconstruction.upload_id == upload.id,
                    col(Reconstruction.building_id).in_(owned_building_ids),
                )
                .values(upload_id=None)
            )
            await self._session.delete(upload)
            await self._session.commit()
        except BaseException:
            await self._session.rollback()
            raise

    async def _require_deletable(self, upload: UserUploads) -> None:
        self.require_uploaded(upload)
        waiting_id = await self._session.scalar(
            select(Reconstruction.id)
            .join(Building, col(Building.id) == col(Reconstruction.building_id))
            .where(
                Building.user_id == upload.user_id,
                Reconstruction.upload_id == upload.id,
                Reconstruction.status == ReconstructionStatus.WAITING_FOR_UPLOAD,
                col(Reconstruction.deleted_at).is_(None),
            )
            .limit(1)
        )
        if waiting_id is not None:
            raise UploadConflictError("Reconstructions are waiting for this upload")

    async def _get_for_update(
        self,
        upload_id: UUID,
        *,
        user_id: UUID | None = None,
        include_deleted: bool = False,
    ) -> UserUploads:
        query = select(UserUploads).where(UserUploads.id == upload_id)
        if user_id is not None:
            query = query.where(UserUploads.user_id == user_id)
        if not include_deleted:
            query = query.where(col(UserUploads.deleted_at).is_(None))

        upload = await self._session.scalar(
            query.with_for_update().execution_options(populate_existing=True)
        )
        if upload is None:
            raise UploadNotFoundError("Upload not found")
        return upload

    async def _commit_and_refresh(self, upload: UserUploads) -> None:
        try:
            await self._session.commit()
        except BaseException:
            await self._session.rollback()
            raise
        await self._session.refresh(upload)
