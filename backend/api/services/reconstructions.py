from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from pathlib import Path
from typing import Literal
from uuid import UUID

from sqlalchemy.dialects.postgresql import insert
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession
from starlette.concurrency import run_in_threadpool

from api.config import config
from api.lib.compute import scitas as scitas_compute
from api.lib.upload_storage import validate_completed_file
from api.lib.workflows import common as workflow_common
from api.models.building import Building
from api.models.pagination import Page
from api.models.reconstruction import (
    Reconstruction,
    ReconstructionArtifactUpdate,
    ReconstructionStatus,
)
from api.models.uploads import UploadStatus, UserUploads
from api.models.user import utc_now
from api.models.workflows import SplatGenerationWorkflowSettings

logger = logging.getLogger(__name__)

SortOrder = Literal["asc", "desc"]


class ReconstructionNotFoundError(Exception):
    pass


class ReconstructionInputNotFoundError(Exception):
    pass


class ReconstructionConflictError(Exception):
    pass


class ReconstructionCreationError(Exception):
    """Creation failed after a reconstruction row had been persisted."""

    def __init__(self, message: str, reconstruction: Reconstruction) -> None:
        super().__init__(message)
        self.reconstruction = reconstruction


class ReconstructionSchedulingError(ReconstructionCreationError):
    pass


class ReconstructionService:
    """Persist reconstructions and coordinate their Prefect workflow lifecycle."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(
        self,
        reconstruction_id: UUID,
        *,
        building_id: UUID,
    ) -> Reconstruction | None:
        result = await self._session.exec(
            select(Reconstruction).where(
                Reconstruction.id == reconstruction_id,
                Reconstruction.building_id == building_id,
                col(Reconstruction.deleted_at).is_(None),
            )
        )
        return result.first()

    async def list(
        self,
        *,
        building_id: UUID,
        offset: int = 0,
        limit: int = 100,
        sort_order: SortOrder = "desc",
    ) -> Page[Reconstruction]:
        if offset < 0:
            raise ValueError("offset must be non-negative")
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        if sort_order not in ("asc", "desc"):
            raise ValueError("sort_order must be asc or desc")

        ordering = (
            (col(Reconstruction.created_at).asc(), col(Reconstruction.id).asc())
            if sort_order == "asc"
            else (col(Reconstruction.created_at).desc(), col(Reconstruction.id).desc())
        )

        query = select(Reconstruction).where(
            Reconstruction.building_id == building_id,
            col(Reconstruction.deleted_at).is_(None),
        )
        total = (
            await self._session.exec(select(func.count()).select_from(query.subquery()))
        ).one()
        result = await self._session.exec(
            query.order_by(*ordering).offset(offset).limit(limit)
        )
        return Page(items=list(result.all()), total=total)

    async def add_from_upload(
        self,
        *,
        user_id: UUID,
        building_id: UUID,
        upload_id: UUID,
        settings: SplatGenerationWorkflowSettings,
    ) -> Reconstruction:
        """Add a waiting reconstruction to the caller's transaction."""

        await self._lock_submission_building(building_id, user_id=user_id)
        await self._validate_submission_upload(upload_id, user_id=user_id)

        reconstruction = Reconstruction(
            building_id=building_id,
            upload_id=upload_id,
            status=ReconstructionStatus.WAITING_FOR_UPLOAD,
            settings=settings.model_dump(mode="json"),
        )
        self._session.add(reconstruction)
        await self._session.flush()
        return reconstruction

    async def put_from_upload(
        self,
        reconstruction_id: UUID,
        *,
        user_id: UUID,
        building_id: UUID,
        upload_id: UUID,
        settings: SplatGenerationWorkflowSettings,
    ) -> Reconstruction:
        """Accept a client-assigned reconstruction and check its source after commit."""

        submitted_settings = settings.model_dump(mode="json")
        try:
            await self._lock_submission_building(building_id, user_id=user_id)
            existing = await self._session.get(
                Reconstruction,
                reconstruction_id,
                populate_existing=True,
            )
            if existing is None:
                await self._validate_submission_upload(
                    upload_id,
                    user_id=user_id,
                    allow_missing=True,
                )
                now = utc_now()
                statement = (
                    insert(Reconstruction)
                    .values(
                        id=reconstruction_id,
                        building_id=building_id,
                        upload_id=upload_id,
                        settings=submitted_settings,
                        status=ReconstructionStatus.WAITING_FOR_UPLOAD,
                        progress=0.0,
                        created_at=now,
                        updated_at=now,
                    )
                    .on_conflict_do_nothing(index_elements=[col(Reconstruction.id)])
                    .returning(col(Reconstruction.id))
                )
                if await self._session.scalar(statement) is None:
                    existing = await self._session.get(
                        Reconstruction,
                        reconstruction_id,
                        populate_existing=True,
                    )
                    if existing is None:
                        raise ReconstructionNotFoundError

            if existing is not None:
                if existing.building_id != building_id:
                    raise ReconstructionNotFoundError
                if existing.deleted_at is not None:
                    raise ReconstructionConflictError("Reconstruction has been deleted")
                # A hard-deleted source leaves a null reference that can still be replayed.
                if (
                    existing.upload_id not in (None, upload_id)
                    or existing.settings != submitted_settings
                ):
                    raise ReconstructionConflictError(
                        "Reconstruction ID is already registered with different input"
                    )

            await self._session.commit()
        except BaseException:
            await self._session.rollback()
            raise

        return await self.schedule_if_ready(reconstruction_id)

    async def _lock_submission_building(
        self,
        building_id: UUID,
        *,
        user_id: UUID,
    ) -> None:
        owned_id = await self._session.scalar(
            select(Building.id)
            .where(
                Building.id == building_id,
                Building.user_id == user_id,
                col(Building.deleted_at).is_(None),
            )
            .with_for_update()
        )
        if owned_id is None:
            raise ReconstructionInputNotFoundError("Building not found")

    async def _validate_submission_upload(
        self,
        upload_id: UUID,
        *,
        user_id: UUID,
        allow_missing: bool = False,
    ) -> None:
        upload = await self._session.scalar(
            select(UserUploads)
            .where(UserUploads.id == upload_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if upload is None:
            if allow_missing:
                return
            raise ReconstructionInputNotFoundError("Upload not found")
        if upload.user_id != user_id or upload.deleted_at is not None:
            raise ReconstructionInputNotFoundError("Upload not found")
        if upload.status not in (UploadStatus.PENDING, UploadStatus.UPLOADED):
            raise ReconstructionConflictError("Upload has failed")
        if upload.status == UploadStatus.UPLOADED:
            validate_completed_file(Path(upload.file_path), upload.size_bytes)

    async def schedule_waiting_for_upload(
        self,
        upload_id: UUID,
        *,
        user_id: UUID,
    ) -> None:
        """Dispatch waiting rows independently after upload persistence succeeds."""

        result = await self._session.exec(
            select(Reconstruction.id)
            .join(Building, col(Building.id) == col(Reconstruction.building_id))
            .where(
                Building.user_id == user_id,
                Reconstruction.upload_id == upload_id,
                Reconstruction.status == ReconstructionStatus.WAITING_FOR_UPLOAD,
                col(Reconstruction.deleted_at).is_(None),
            )
            .order_by(col(Reconstruction.created_at), col(Reconstruction.id))
        )
        for reconstruction_id in result.all():
            try:
                await self.schedule_if_ready(reconstruction_id)
            except ReconstructionNotFoundError:
                # A waiting row may have been deleted after the scan.
                continue
            except ReconstructionSchedulingError:
                # The existing scheduling path records the failure on this row.
                # A failed reconstruction must not reject a completed upload.
                logger.exception(
                    "Failed to schedule reconstruction %s after upload %s",
                    reconstruction_id,
                    upload_id,
                )

    async def schedule_if_ready(
        self,
        reconstruction_id: UUID,
    ) -> Reconstruction:
        """Schedule a committed waiting row, rereading upload readiness.

        Publishing the row before this read ensures that either upload
        completion's scan finds it, or this read observes the completed upload.
        """

        scheduling_error: Exception | None = None
        try:
            reconstruction = await self._get_for_update(reconstruction_id)
            if reconstruction.status != ReconstructionStatus.WAITING_FOR_UPLOAD:
                await self._session.commit()
                return reconstruction

            upload = await self._session.scalar(
                select(UserUploads)
                .join(Building, col(Building.user_id) == col(UserUploads.user_id))
                .where(
                    Building.id == reconstruction.building_id,
                    UserUploads.id == reconstruction.upload_id,
                )
                .execution_options(populate_existing=True)
            )
            if upload is None and reconstruction.upload_id is not None:
                await self._session.commit()
                return reconstruction

            if (
                upload is None
                or upload.deleted_at is not None
                or upload.status == UploadStatus.FAILED
            ):
                reconstruction.status = ReconstructionStatus.FAILED
                reconstruction.error_message = "Source upload is unavailable"
            elif upload.status == UploadStatus.UPLOADED:
                reconstruction.status = ReconstructionStatus.PREPARING
                try:
                    workflow_id = await self._register_workflow(reconstruction, upload)
                except Exception as exc:
                    scheduling_error = exc
                    reconstruction.status = ReconstructionStatus.FAILED
                    reconstruction.error_message = f"{type(exc).__name__}: {exc}"
                else:
                    reconstruction.prefect_workflow_id = workflow_id
                    reconstruction.status = ReconstructionStatus.SCHEDULED
                    reconstruction.error_message = None
            else:
                await self._session.commit()
                return reconstruction

            reconstruction.updated_at = utc_now()
            await self._session.flush()
            await self._session.refresh(reconstruction)
            await self._session.commit()
        except BaseException:
            await self._session.rollback()
            raise

        if scheduling_error is not None:
            raise ReconstructionSchedulingError(
                "Failed to prepare or schedule reconstruction workflow",
                reconstruction,
            ) from scheduling_error
        return reconstruction

    async def _register_workflow(
        self,
        reconstruction: Reconstruction,
        upload: UserUploads,
    ) -> UUID:
        """Prepare and register a run without releasing the caller's row lock."""

        from api.lib.workflows.splat_generation import (
            SplatGenerationArtifact,
            schedule_splat_generation_from_upload,
        )

        artifact = SplatGenerationArtifact(
            artifact_id=reconstruction.id,
            storage_root=workflow_common.WORKFLOW_DATA_DIRECTORY,
        )
        video_path = Path(upload.file_path).resolve()
        reconstruction.workspace_directory = str(artifact.root_directory.resolve())
        reconstruction.input_video_path = str(video_path)
        async with asyncio.timeout(config.PREFECT_SUBMISSION_TIMEOUT_SECONDS):
            return await schedule_splat_generation_from_upload(
                artifact=artifact,
                video_path=video_path,
                settings=SplatGenerationWorkflowSettings.model_validate(
                    reconstruction.settings
                ),
                owner_id=upload.user_id,
                reconstruction_id=reconstruction.id,
            )

    async def cancel(self, reconstruction_id: UUID) -> Reconstruction:
        """Publish cancellation before contacting external workers."""

        try:
            reconstruction = await self._get_for_update(reconstruction_id)
            if reconstruction.status == ReconstructionStatus.CANCELLED:
                await self._session.commit()
                return reconstruction
            if reconstruction.status not in {
                ReconstructionStatus.WAITING_FOR_UPLOAD,
                ReconstructionStatus.PREPARING,
                ReconstructionStatus.SCHEDULED,
                ReconstructionStatus.RUNNING,
                ReconstructionStatus.CANCELLING,
            }:
                raise ReconstructionConflictError(
                    "Reconstruction is not processing "
                    f"(current status: {reconstruction.status})"
                )

            if (
                reconstruction.status == ReconstructionStatus.WAITING_FOR_UPLOAD
                and reconstruction.prefect_workflow_id is None
            ):
                reconstruction.mark_terminal_in_memory(
                    ReconstructionStatus.CANCELLED,
                    "Cancellation requested",
                )
            elif reconstruction.status != ReconstructionStatus.CANCELLING:
                reconstruction.status = ReconstructionStatus.CANCELLING
                reconstruction.current_step = None
                reconstruction.error_message = "Cancellation requested"
            reconstruction.updated_at = utc_now()
            self._session.add(reconstruction)
            await self._session.commit()

            # Release the row lock so reads see the request and the workflow's
            # cancellation hook can persist its final state independently.
            if reconstruction.status == ReconstructionStatus.CANCELLING:
                await self._cancel_external_work(reconstruction)
            await self._session.refresh(reconstruction)
            return reconstruction
        except BaseException:
            await self._session.rollback()
            raise

    async def _cancel_external_work(self, reconstruction: Reconstruction) -> None:
        """Request external cancellation without changing the database transaction."""

        if (
            reconstruction.status
            in {
                ReconstructionStatus.PREPARING,
                ReconstructionStatus.SCHEDULED,
                ReconstructionStatus.RUNNING,
                ReconstructionStatus.CANCELLING,
            }
            and reconstruction.prefect_workflow_id is not None
        ):
            try:
                await workflow_common.cancel_workflow(
                    reconstruction.prefect_workflow_id
                )
            except workflow_common.WorkflowNotFoundError:
                pass

        if config.USE_SCITAS:
            try:
                await run_in_threadpool(
                    scitas_compute.cancel_registered_jobs, reconstruction.id.hex
                )
            except Exception:
                logger.exception(
                    "Failed to cancel Slurm jobs for reconstruction %s",
                    reconstruction.id,
                )

    async def soft_delete(
        self,
        reconstruction_id: UUID,
        *,
        building_id: UUID,
        user_id: UUID,
    ) -> None:
        try:
            reconstruction = await self._session.scalar(
                select(Reconstruction)
                .join(Building, col(Building.id) == col(Reconstruction.building_id))
                .where(
                    Reconstruction.id == reconstruction_id,
                    Reconstruction.building_id == building_id,
                    Building.user_id == user_id,
                )
                .with_for_update(of=Reconstruction)
                .execution_options(populate_existing=True)
            )
            if reconstruction is None:
                raise ReconstructionNotFoundError

            await self._soft_delete_locked(reconstruction, deleted_at=utc_now())
            await self._session.commit()
        except BaseException:
            await self._session.rollback()
            raise

    async def _soft_delete_locked(
        self,
        reconstruction: Reconstruction,
        *,
        deleted_at: datetime,
    ) -> None:
        if reconstruction.deleted_at is not None:
            return

        await self._clean_up_locked(reconstruction)
        reconstruction.deleted_at = deleted_at
        reconstruction.updated_at = deleted_at

    async def delete(self, reconstruction_id: UUID) -> None:
        """Cancel external work and delete under the same registration lock."""

        try:
            reconstruction = await self._get_for_update(
                reconstruction_id, include_deleted=True
            )
            await self._delete_locked(reconstruction)
            await self._session.commit()
        except BaseException:
            await self._session.rollback()
            raise

    async def _delete_locked(self, reconstruction: Reconstruction) -> None:
        """Delete an already locked row; the caller owns the commit."""

        await self._clean_up_locked(reconstruction)
        await self._session.delete(reconstruction)

    async def _clean_up_locked(self, reconstruction: Reconstruction) -> None:
        from api.lib.workflows.splat_generation import SplatGenerationArtifact

        if reconstruction.deleted_at is None:
            await self._cancel_external_work(reconstruction)
        SplatGenerationArtifact.load(
            reconstruction.id,
            workflow_common.WORKFLOW_DATA_DIRECTORY,
        ).remove()

    async def mark_running(
        self,
        reconstruction_id: UUID,
        *,
        prefect_workflow_id: UUID,
    ) -> Reconstruction:
        try:
            reconstruction = await self._get_for_update(reconstruction_id)
            changed = reconstruction.mark_running_in_memory(prefect_workflow_id)
            if changed:
                reconstruction.updated_at = utc_now()
                self._session.add(reconstruction)
            await self._session.commit()
            return reconstruction
        except BaseException:
            await self._session.rollback()
            raise

    async def record_progress(
        self,
        reconstruction_id: UUID,
        *,
        progress: float,
        artifact_changes: ReconstructionArtifactUpdate | None = None,
        current_step: str | None = None,
    ) -> Reconstruction:
        try:
            reconstruction = await self._get_for_update(reconstruction_id)
            changed = reconstruction.record_progress_in_memory(
                progress,
                artifact_update=artifact_changes,
                current_step=current_step,
            )
            if changed:
                reconstruction.updated_at = utc_now()
                self._session.add(reconstruction)
            await self._session.commit()
            return reconstruction
        except BaseException:
            await self._session.rollback()
            raise

    async def mark_completed(
        self,
        reconstruction_id: UUID,
        *,
        artifacts: ReconstructionArtifactUpdate,
    ) -> Reconstruction:
        try:
            reconstruction = await self._get_for_update(reconstruction_id)
            changed = reconstruction.mark_completed_in_memory(artifacts)
            if changed:
                reconstruction.updated_at = utc_now()
                self._session.add(reconstruction)
            await self._session.commit()
            return reconstruction
        except BaseException:
            await self._session.rollback()
            raise

    async def mark_failed(
        self,
        reconstruction_id: UUID,
        *,
        error_message: str,
    ) -> Reconstruction:
        try:
            reconstruction = await self._get_for_update(reconstruction_id)
            changed = reconstruction.mark_terminal_in_memory(
                ReconstructionStatus.FAILED,
                error_message,
            )
            if changed:
                reconstruction.updated_at = utc_now()
                self._session.add(reconstruction)
            await self._session.commit()
            return reconstruction
        except BaseException:
            await self._session.rollback()
            raise

    async def mark_cancelled(
        self,
        reconstruction_id: UUID,
        *,
        error_message: str | None = None,
    ) -> Reconstruction:
        try:
            reconstruction = await self._get_for_update(reconstruction_id)
            changed = reconstruction.mark_terminal_in_memory(
                ReconstructionStatus.CANCELLED,
                error_message,
            )
            if changed:
                reconstruction.updated_at = utc_now()
                self._session.add(reconstruction)
            await self._session.commit()
            return reconstruction
        except BaseException:
            await self._session.rollback()
            raise

    async def mark_crashed(
        self,
        reconstruction_id: UUID,
        *,
        error_message: str | None = None,
    ) -> Reconstruction:
        try:
            reconstruction = await self._get_for_update(reconstruction_id)
            changed = reconstruction.mark_terminal_in_memory(
                ReconstructionStatus.CRASHED,
                error_message,
            )
            if changed:
                reconstruction.updated_at = utc_now()
                self._session.add(reconstruction)
            await self._session.commit()
            return reconstruction
        except BaseException:
            await self._session.rollback()
            raise

    async def _get_for_update(
        self,
        reconstruction_id: UUID,
        *,
        include_deleted: bool = False,
    ) -> Reconstruction:
        query = select(Reconstruction).where(Reconstruction.id == reconstruction_id)
        if not include_deleted:
            query = query.where(col(Reconstruction.deleted_at).is_(None))
        reconstruction = await self._session.scalar(
            query.with_for_update().execution_options(populate_existing=True)
        )
        if reconstruction is None:
            raise ReconstructionNotFoundError
        return reconstruction
