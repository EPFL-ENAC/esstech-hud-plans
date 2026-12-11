from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict
from pydantic import Field as PydanticField
from sqlalchemy import (
    JSON,
    CheckConstraint,
    Column,
    DateTime,
    Index,
    String,
    Uuid,
)
from sqlalchemy.orm import relationship
from sqlmodel import Field, Relationship, SQLModel

from api.models.user import utc_now
from api.models.workflows import SplatGenerationWorkflowSettings

if TYPE_CHECKING:
    from api.models.building import Building


class ReconstructionStatus(StrEnum):
    WAITING_FOR_UPLOAD = "waiting_for_upload"
    PREPARING = "preparing"
    SCHEDULED = "scheduled"
    RUNNING = "running"
    CANCELLING = "cancelling"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    CRASHED = "crashed"


class ReconstructionSummary(BaseModel):
    """Status of one reconstruction attempt, without its artifacts or history."""

    id: UUID
    status: ReconstructionStatus
    progress: float = PydanticField(ge=0, le=1)

    @classmethod
    def from_reconstruction(
        cls,
        reconstruction: Reconstruction,
    ) -> ReconstructionSummary:
        return cls(
            id=reconstruction.id,
            status=reconstruction.status,
            progress=reconstruction.progress,
        )


class ReconstructionArtifactUpdate(BaseModel):
    """Artifact paths produced while a reconstruction workflow advances."""

    workspace_directory: str | None = None
    input_video_path: str | None = None
    raw_frames_directory: str | None = None
    frames_directory: str | None = None
    colmap_directory: str | None = None
    splat_path: str | None = None


class ReconstructionRead(BaseModel):
    """Reconstruction representation returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    building_id: UUID
    upload_id: UUID | None
    prefect_workflow_id: UUID | None
    status: ReconstructionStatus
    progress: float
    current_step: str | None
    error_message: str | None
    settings: SplatGenerationWorkflowSettings
    workspace_directory: str | None
    input_video_path: str | None
    raw_frames_directory: str | None
    frames_directory: str | None
    colmap_directory: str | None
    splat_path: str | None
    created_at: datetime
    updated_at: datetime


class Reconstruction(SQLModel, table=True):  # type: ignore[call-arg]
    """A building reconstruction orchestrated by a Prefect flow run."""

    __tablename__ = "reconstructions"
    __table_args__ = (
        Index(
            "ix_reconstructions_building_created_id", "building_id", "created_at", "id"
        ),
        CheckConstraint(
            "progress BETWEEN 0 AND 1",
            name="ck_reconstructions_progress_range",
        ),
        CheckConstraint(
            "status IN ("
            "'waiting_for_upload', 'preparing', 'scheduled', 'running', 'cancelling', 'completed', "
            "'failed', 'cancelled', 'crashed'"
            ")",
            name="ck_reconstructions_status",
        ),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    building_id: UUID = Field(
        foreign_key="buildings.id",
        ondelete="CASCADE",
        index=True,
    )
    upload_id: UUID | None = Field(
        default=None,
        sa_column=Column(Uuid, nullable=True, index=True),
    )
    prefect_workflow_id: UUID | None = Field(default=None, index=True, unique=True)
    status: ReconstructionStatus = Field(
        default=ReconstructionStatus.PREPARING,
        sa_column=Column(String, nullable=False),
    )
    progress: float = Field(default=0.0, ge=0, le=1)
    current_step: str | None = Field(
        default=None,
        sa_column=Column(String, nullable=True),
    )
    error_message: str | None = None
    settings: dict[str, object] = Field(sa_column=Column(JSON, nullable=False))

    workspace_directory: str | None = None
    input_video_path: str | None = None
    raw_frames_directory: str | None = None
    frames_directory: str | None = None
    colmap_directory: str | None = None
    splat_path: str | None = None

    created_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    updated_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    deleted_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    building: Building | None = Relationship(
        sa_relationship=relationship("Building", back_populates="reconstructions")
    )

    def apply_artifact_update_in_memory(
        self,
        update: ReconstructionArtifactUpdate,
    ) -> bool:
        """Apply explicitly supplied artifact paths without persisting the row."""

        changed = False
        for field_name, value in update.model_dump(exclude_unset=True).items():
            if getattr(self, field_name) != value:
                setattr(self, field_name, value)
                changed = True
        return changed

    def mark_scheduled_in_memory(self, prefect_workflow_id: UUID) -> None:
        """Record scheduling without moving a running row backwards."""

        self.prefect_workflow_id = prefect_workflow_id
        if self.status == ReconstructionStatus.PREPARING:
            self.status = ReconstructionStatus.SCHEDULED

    def mark_running_in_memory(self, prefect_workflow_id: UUID) -> bool:
        """Apply the running transition unless cancellation or completion won."""

        if self.status in {
            ReconstructionStatus.CANCELLING,
            ReconstructionStatus.COMPLETED,
            ReconstructionStatus.CANCELLED,
            ReconstructionStatus.CRASHED,
        }:
            return False

        self.prefect_workflow_id = prefect_workflow_id
        self.status = ReconstructionStatus.RUNNING
        self.progress = max(self.progress, 0.05)
        self.error_message = None
        return True

    def record_progress_in_memory(
        self,
        progress: float,
        artifact_update: ReconstructionArtifactUpdate | None = None,
        *,
        current_step: str | None = None,
    ) -> bool:
        """Apply workflow progress, step, and artifacts without persisting the row."""

        if not 0 <= progress <= 1:
            raise ValueError("progress must be between 0 and 1")
        if self.status in {
            ReconstructionStatus.CANCELLING,
            ReconstructionStatus.COMPLETED,
            ReconstructionStatus.FAILED,
            ReconstructionStatus.CANCELLED,
            ReconstructionStatus.CRASHED,
        }:
            return False

        changed = False
        if progress > self.progress:
            self.progress = progress
            changed = True
        if (
            self.status == ReconstructionStatus.RUNNING
            and current_step is not None
            and current_step != self.current_step
        ):
            self.current_step = current_step
            changed = True
        if artifact_update is not None:
            changed = self.apply_artifact_update_in_memory(artifact_update) or changed
        return changed

    def mark_completed_in_memory(
        self,
        artifacts: ReconstructionArtifactUpdate,
    ) -> bool:
        """Apply successful completion and its final artifacts."""

        if self.status in {
            ReconstructionStatus.CANCELLING,
            ReconstructionStatus.CANCELLED,
            ReconstructionStatus.COMPLETED,
        }:
            return False
        self.apply_artifact_update_in_memory(artifacts)
        self.status = ReconstructionStatus.COMPLETED
        self.progress = 1.0
        self.current_step = None
        self.error_message = None
        return True

    def mark_terminal_in_memory(
        self,
        status: ReconstructionStatus,
        error_message: str | None,
    ) -> bool:
        """Apply a non-successful terminal state without persisting the row."""

        if status not in {
            ReconstructionStatus.FAILED,
            ReconstructionStatus.CANCELLED,
            ReconstructionStatus.CRASHED,
        }:
            raise ValueError("status must be failed, cancelled, or crashed")
        if self.status in {
            ReconstructionStatus.COMPLETED,
            ReconstructionStatus.CANCELLED,
        } or (
            self.status == ReconstructionStatus.CANCELLING
            and status != ReconstructionStatus.CANCELLED
        ):
            return False

        self.status = status
        self.current_step = None
        self.error_message = error_message
        return True
