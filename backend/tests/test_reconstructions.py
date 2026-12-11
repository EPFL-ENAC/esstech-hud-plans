import asyncio
import errno
import json
import threading
from collections.abc import AsyncIterator, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import UUID, uuid4

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, select
from sqlmodel.ext.asyncio.session import AsyncSession

from api.config import config
from api.db import get_session
from api.lib.compute import point_cloud as point_cloud_compute
from api.lib.compute import scitas as scitas_compute
from api.lib.compute.point_cloud import (
    POINT_CLOUD_BINARY_FILENAME,
    POINT_CLOUD_META_FILENAME,
)
from api.lib.tus import TUS_HOOK_SECRET_HEADER
from api.lib.upload_storage import upload_file_path
from api.lib.workflows import common as workflow_common
from api.lib.workflows import splat_generation as splat_workflow
from api.lib.workflows.common import WorkflowNotFoundError
from api.models.building import Building
from api.models.idempotency import IdempotencyRecords, IdempotencyStatus
from api.models.pagination import Page
from api.models.reconstruction import (
    Reconstruction,
    ReconstructionArtifactUpdate,
    ReconstructionRead,
    ReconstructionStatus,
)
from api.models.uploads import UploadStatus, UserUploads
from api.models.user import User, utc_now
from api.models.workflows import (
    FramePickerSettings,
    ObjectMaskSettings,
    SpirulaGeometrySettings,
    SpirulaSfmSettings,
    SplatGenerationWorkflowSettings,
)
from api.services.auth import require_user
from api.services.buildings import BuildingService
from api.services.idempotency import IdempotencyService
from api.services.reconstructions import (
    ReconstructionConflictError,
    ReconstructionService,
    SortOrder,
)
from api.views import buildings as building_views
from api.views import reconstructions as reconstruction_views
from api.views import tus as tus_views
from api.views import uploads as upload_views

USER_ID = UUID("00000000-0000-0000-0000-000000000001")
OTHER_USER_ID = UUID("00000000-0000-0000-0000-000000000002")
BUILDING_ID = UUID("10000000-0000-0000-0000-000000000001")
OTHER_BUILDING_ID = UUID("10000000-0000-0000-0000-000000000002")
WORKFLOW_ID = UUID("20000000-0000-0000-0000-000000000001")


def _stored_reconstruction(
    tmp_path: Path,
    building_id: UUID,
    *,
    status: ReconstructionStatus,
    workflow_id: UUID | None = None,
) -> tuple[Reconstruction, Path]:
    artifact_id = uuid4()
    root = tmp_path / artifact_id.hex
    root.mkdir(parents=True)
    video_path = tmp_path / "uploads" / uuid4().hex / "input.mp4"
    video_path.parent.mkdir(parents=True)
    video_path.write_bytes(b"video bytes")
    (root / "frames").mkdir()
    (root / "frames_raw").mkdir()
    (root / "colmap").mkdir()
    splat_path = root / "splat.ply"
    splat_path.write_bytes(b"splat bytes")
    reconstruction = Reconstruction(
        id=artifact_id,
        building_id=building_id,
        settings={},
        status=status,
        prefect_workflow_id=workflow_id,
        workspace_directory=str(root.resolve()),
        input_video_path=str(video_path.resolve()),
        splat_path=str(splat_path.resolve()),
    )
    return reconstruction, root


@asynccontextmanager
async def reconstruction_service() -> AsyncIterator[
    tuple[ReconstructionService, AsyncSession, AsyncEngine, Building, Building]
]:
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        poolclass=StaticPool,
    )
    async with engine.begin() as connection:
        await connection.run_sync(SQLModel.metadata.create_all)

    try:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            first = Building(
                id=BUILDING_ID,
                user_id=USER_ID,
                name="BC",
                latitude=46.518,
                longitude=6.563,
            )
            second = Building(
                id=OTHER_BUILDING_ID,
                user_id=OTHER_USER_ID,
                name="Other",
                latitude=47.0,
                longitude=7.0,
            )
            session.add_all(
                [
                    User(id=USER_ID, keycloak_sub="subject-1"),
                    User(id=OTHER_USER_ID, keycloak_sub="subject-2"),
                    first,
                    second,
                ]
            )
            await session.commit()
            yield ReconstructionService(session), session, engine, first, second
    finally:
        await engine.dispose()


def test_reconstruction_model_boundaries_and_relationship() -> None:
    assert issubclass(ReconstructionRead, BaseModel)
    assert issubclass(ReconstructionArtifactUpdate, BaseModel)
    assert not issubclass(ReconstructionRead, SQLModel)
    assert not issubclass(ReconstructionArtifactUpdate, SQLModel)
    assert Reconstruction.__tablename__ == "reconstructions"
    assert (
        Building.__mapper__.relationships["reconstructions"].back_populates
        == "building"
    )
    assert (
        Reconstruction.__mapper__.relationships["building"].back_populates
        == "reconstructions"
    )


def test_reconstruction_applies_artifact_updates_in_memory() -> None:
    reconstruction = Reconstruction(
        building_id=BUILDING_ID,
        settings={},
        frames_directory="/old/frames",
        splat_path="/old/splat.ply",
    )

    changed = reconstruction.apply_artifact_update_in_memory(
        ReconstructionArtifactUpdate(
            frames_directory="/new/frames",
            splat_path=None,
        )
    )

    assert changed is True
    assert reconstruction.frames_directory == "/new/frames"
    assert reconstruction.splat_path is None
    assert (
        reconstruction.apply_artifact_update_in_memory(
            ReconstructionArtifactUpdate(frames_directory="/new/frames")
        )
        is False
    )


def test_reconstruction_lifecycle_mutations_are_in_memory() -> None:
    reconstruction = Reconstruction(building_id=BUILDING_ID, settings={})

    reconstruction.mark_scheduled_in_memory(WORKFLOW_ID)
    assert reconstruction.status == ReconstructionStatus.SCHEDULED
    assert reconstruction.prefect_workflow_id == WORKFLOW_ID

    assert reconstruction.mark_running_in_memory(WORKFLOW_ID) is True
    assert reconstruction.status == ReconstructionStatus.RUNNING
    assert reconstruction.progress == 0.05

    assert reconstruction.record_progress_in_memory(0.4) is True
    assert reconstruction.progress == 0.4
    assert reconstruction.record_progress_in_memory(0.2) is False
    assert reconstruction.progress == 0.4

    assert (
        reconstruction.mark_terminal_in_memory(
            ReconstructionStatus.FAILED,
            "COLMAP failed",
        )
        is True
    )
    assert reconstruction.status == ReconstructionStatus.FAILED
    assert reconstruction.error_message == "COLMAP failed"
    assert reconstruction.record_progress_in_memory(0.8) is False

    reconstruction.mark_completed_in_memory(
        ReconstructionArtifactUpdate(splat_path="/data/splat.ply")
    )
    assert reconstruction.status == ReconstructionStatus.COMPLETED
    assert reconstruction.progress == 1.0
    assert reconstruction.error_message is None
    assert reconstruction.splat_path == "/data/splat.ply"
    assert (
        reconstruction.mark_terminal_in_memory(
            ReconstructionStatus.CRASHED,
            "late hook",
        )
        is False
    )
    assert reconstruction.status == ReconstructionStatus.COMPLETED


def test_reconstruction_lifecycle_preserves_progress_and_partial_artifacts() -> None:
    async def run() -> None:
        async with reconstruction_service() as (service, session, _, building, _):
            reconstruction = Reconstruction(
                building_id=building.id,
                settings=SplatGenerationWorkflowSettings().model_dump(mode="json"),
            )
            session.add(reconstruction)
            await session.commit()
            await session.refresh(reconstruction)

            running = await service.mark_running(
                reconstruction.id,
                prefect_workflow_id=WORKFLOW_ID,
            )
            assert running.status == ReconstructionStatus.RUNNING
            assert running.progress == 0.05
            assert running.current_step is None

            started = await service.record_progress(
                reconstruction.id,
                progress=0.05,
                current_step="extract-video-frames",
            )
            await session.refresh(started)
            assert started.progress == 0.05
            assert (
                ReconstructionRead.model_validate(started).current_step
                == "extract-video-frames"
            )

            progressed = await service.record_progress(
                reconstruction.id,
                progress=0.4,
                artifact_changes=ReconstructionArtifactUpdate(
                    raw_frames_directory="/data/raw",
                    frames_directory="/data/frames",
                ),
            )
            assert progressed.progress == 0.4
            assert progressed.current_step == "extract-video-frames"
            assert progressed.raw_frames_directory == "/data/raw"
            assert progressed.frames_directory == "/data/frames"

            failed = await service.mark_failed(
                reconstruction.id,
                error_message="COLMAP failed",
            )
            assert failed.status == ReconstructionStatus.FAILED
            assert failed.progress == 0.4
            assert failed.current_step is None
            ignored = await service.record_progress(
                reconstruction.id,
                progress=0.9,
                current_step="train-with-spirula",
                artifact_changes=ReconstructionArtifactUpdate(
                    splat_path="/data/invalid.ply"
                ),
            )
            assert ignored.progress == 0.4
            assert ignored.current_step is None
            assert ignored.splat_path is None

            completed_row = Reconstruction(
                building_id=building.id,
                settings=SplatGenerationWorkflowSettings().model_dump(mode="json"),
                status=ReconstructionStatus.RUNNING,
                current_step="generate-plan-point-cloud",
            )
            session.add(completed_row)
            await session.commit()
            await session.refresh(completed_row)
            completed = await service.mark_completed(
                completed_row.id,
                artifacts=ReconstructionArtifactUpdate(
                    workspace_directory="/data/workspace",
                    input_video_path="/data/input.mp4",
                    frames_directory="/data/frames",
                    colmap_directory="/data/colmap",
                    splat_path="/data/splat.ply",
                ),
            )
            assert completed.status == ReconstructionStatus.COMPLETED
            assert completed.progress == 1.0
            assert completed.current_step is None
            assert completed.splat_path == "/data/splat.ply"

    asyncio.run(run())


@pytest.mark.parametrize("read_method", ["get", "list"])
def test_reconstruction_reads_are_read_only(
    monkeypatch: pytest.MonkeyPatch,
    read_method: str,
) -> None:
    async def run() -> None:
        async with reconstruction_service() as (service, session, _, building, _):
            row = Reconstruction(
                building_id=building.id,
                settings={},
                status=ReconstructionStatus.CANCELLING,
                prefect_workflow_id=WORKFLOW_ID,
                error_message="Cancellation requested",
            )
            session.add(row)
            await session.commit()
            await session.refresh(row)
            expected = ReconstructionRead.model_validate(row).model_dump()
            commit = AsyncMock(wraps=session.commit)
            prefect_client = Mock(
                side_effect=AssertionError(
                    "Reconstruction reads must not contact Prefect"
                )
            )
            monkeypatch.setattr(session, "commit", commit)
            monkeypatch.setattr(workflow_common, "get_client", prefect_client)

            if read_method == "get":
                result = await service.get(row.id, building_id=building.id)
            else:
                page = await service.list(building_id=building.id)
                assert page.total == 1
                result = page.items[0]

            assert result is not None
            assert ReconstructionRead.model_validate(result).model_dump() == expected
            assert not session.dirty
            commit.assert_not_awaited()
            prefect_client.assert_not_called()
            await session.refresh(row)
            assert ReconstructionRead.model_validate(row).model_dump() == expected

    asyncio.run(run())


def test_accepted_cancellation_ignores_late_lifecycle_updates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        async with reconstruction_service() as (service, session, _, building, _):
            row = Reconstruction(
                building_id=building.id,
                settings={},
                status=ReconstructionStatus.RUNNING,
                prefect_workflow_id=WORKFLOW_ID,
                progress=0.4,
                current_step="reconstruct-with-spirula-sfm",
                frames_directory="/existing/frames",
            )
            session.add(row)
            await session.commit()
            cancel = AsyncMock()
            monkeypatch.setattr(workflow_common, "cancel_workflow", cancel)
            monkeypatch.setattr(config, "USE_SCITAS", False)
            cancelling = await service.cancel(row.id)
            assert cancelling.status == ReconstructionStatus.CANCELLING
            assert cancelling.current_step is None
            await service.cancel(row.id)
            expected = ReconstructionRead.model_validate(cancelling).model_dump()
            await service.mark_running(row.id, prefect_workflow_id=WORKFLOW_ID)
            await service.record_progress(
                row.id,
                progress=0.9,
                current_step="train-with-spirula",
                artifact_changes=ReconstructionArtifactUpdate(
                    frames_directory="/late/frames"
                ),
            )
            await service.mark_completed(
                row.id,
                artifacts=ReconstructionArtifactUpdate(splat_path="/late/splat.ply"),
            )
            await service.mark_failed(row.id, error_message="Late failure")
            await service.mark_crashed(row.id, error_message="Late crash")
            await session.refresh(row)
            assert ReconstructionRead.model_validate(row).model_dump() == expected
            assert cancel.await_count == 2
            cancelled = await service.mark_cancelled(row.id, error_message="Cancelled")
            assert cancelled.status == ReconstructionStatus.CANCELLED
            await service.cancel(row.id)
            assert cancel.await_count == 2

    asyncio.run(run())


@pytest.mark.parametrize(
    "status",
    [
        ReconstructionStatus.COMPLETED,
        ReconstructionStatus.FAILED,
        ReconstructionStatus.CRASHED,
    ],
)
def test_cancellation_rejects_other_terminal_states(
    monkeypatch: pytest.MonkeyPatch,
    status: ReconstructionStatus,
) -> None:
    async def run() -> None:
        async with reconstruction_service() as (service, session, _, building, _):
            row = Reconstruction(
                building_id=building.id,
                settings={},
                status=status,
                prefect_workflow_id=WORKFLOW_ID,
            )
            session.add(row)
            await session.commit()
            reconstruction_id = row.id
            cancel = AsyncMock()
            monkeypatch.setattr(workflow_common, "cancel_workflow", cancel)
            with pytest.raises(ReconstructionConflictError, match="not processing"):
                await service.cancel(reconstruction_id)
            await session.refresh(row)
            assert row.status == status
            cancel.assert_not_awaited()

    asyncio.run(run())


def test_registration_timeout_records_failure(
    reconstruction_api: tuple[TestClient, UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, building_id = reconstruction_api
    upload_id, _ = _seed_stored_upload(client)

    async def never_finishes(**kwargs):
        await asyncio.Event().wait()

    monkeypatch.setattr(config, "PREFECT_SUBMISSION_TIMEOUT_SECONDS", 0.01)
    monkeypatch.setattr(
        splat_workflow, "schedule_splat_generation_from_upload", never_finishes
    )
    response = client.post(
        _from_upload_url(building_id, False),
        headers={"Idempotency-Key": str(uuid4())},
        json={"upload_id": str(upload_id)},
    )
    assert response.status_code == 503
    reconstruction_id = response.json()["detail"]["reconstruction_id"]
    row = client.get(
        f"/buildings/{building_id}/reconstructions/{reconstruction_id}"
    ).json()
    assert row["status"] == "failed"
    assert row["prefect_workflow_id"] is None
    assert row["error_message"].startswith("TimeoutError:")


def test_reconstruction_list_validates_pagination() -> None:
    async def run() -> None:
        async with reconstruction_service() as (service, _, _, building, _):
            for offset, limit in ((-1, 100), (0, 0), (0, 101)):
                with pytest.raises(ValueError):
                    await service.list(
                        building_id=building.id, offset=offset, limit=limit
                    )

    asyncio.run(run())


@pytest.mark.parametrize("sort_order", ["asc", "desc"])
def test_reconstruction_list_sorting_and_pagination(sort_order: SortOrder) -> None:
    async def run() -> None:
        async with reconstruction_service() as (service, session, _, building, other):
            timestamp = datetime(2026, 9, 8, tzinfo=UTC)
            oldest = Reconstruction(
                id=UUID(int=30),
                building_id=building.id,
                settings={},
                created_at=timestamp - timedelta(days=1),
            )
            first_tie = Reconstruction(
                id=UUID(int=10),
                building_id=building.id,
                settings={},
                created_at=timestamp,
            )
            second_tie = Reconstruction(
                id=UUID(int=20),
                building_id=building.id,
                settings={},
                created_at=timestamp,
            )
            foreign = Reconstruction(
                building_id=other.id,
                settings={},
                created_at=timestamp + timedelta(days=1),
            )
            session.add_all([second_tie, foreign, oldest, first_tie])
            await session.commit()
            expected = [oldest, first_tie, second_tie]
            assert (await service.list(building_id=building.id)).items == list(
                reversed(expected)
            )
            if sort_order == "desc":
                expected.reverse()
            assert (
                await service.list(building_id=building.id, sort_order=sort_order)
            ).items == expected
            pages = [
                await service.list(
                    building_id=building.id, sort_order=sort_order, offset=i, limit=1
                )
                for i in range(4)
            ]
            assert all(page.total == len(expected) for page in pages)
            assert [page.items for page in pages] == [[item] for item in expected] + [
                []
            ]

    asyncio.run(run())


@pytest.fixture
def reconstruction_api(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    sqlite_idempotency_lock: None,
) -> Iterator[tuple[TestClient, UUID]]:
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        poolclass=StaticPool,
    )
    tus_dir = tmp_path / "tus-uploads"
    tus_dir.mkdir()
    monkeypatch.setattr(workflow_common, "WORKFLOW_DATA_DIRECTORY", tmp_path)
    monkeypatch.setattr(config, "TUSD_UPLOAD_DIR", str(tus_dir))
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(config, "TUSD_HOOK_SECRET", "test-hook-secret")

    async def prepare_database() -> None:
        async with engine.begin() as connection:
            await connection.run_sync(SQLModel.metadata.create_all)
        async with AsyncSession(engine, expire_on_commit=False) as session:
            session.add_all(
                [
                    User(id=USER_ID, keycloak_sub="subject-1"),
                    Building(
                        id=BUILDING_ID,
                        user_id=USER_ID,
                        name="BC",
                        latitude=46.518,
                        longitude=6.563,
                    ),
                ]
            )
            await session.commit()

    asyncio.run(prepare_database())

    async def session_override() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session

    async def fake_schedule(**kwargs: object) -> UUID:
        return WORKFLOW_ID

    monkeypatch.setattr(
        splat_workflow, "schedule_splat_generation_from_upload", fake_schedule
    )

    app = FastAPI()
    app.state.upload_database = engine
    app.include_router(building_views.router, prefix="/buildings")
    app.include_router(tus_views.router, prefix="/tus")
    app.include_router(upload_views.router, prefix="/uploads")
    app.include_router(
        reconstruction_views.router,
        prefix="/buildings/{building_id}/reconstructions",
    )
    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[require_user] = lambda: User(
        id=USER_ID,
        keycloak_sub="subject-1",
        terms_accepted_version=config.TERMS_VERSION,
    )

    with TestClient(app) as client:
        yield client, BUILDING_ID

    asyncio.run(engine.dispose())


def test_only_from_upload_submission_routes_are_documented(
    reconstruction_api: tuple[TestClient, UUID],
) -> None:
    client, _ = reconstruction_api
    schema = client.get("/openapi.json").json()
    paths = schema["paths"]
    assert "/buildings/from-reconstruction/resumable" not in paths
    assert "/buildings/{building_id}/reconstructions/resumable" not in paths
    for path in (
        "/buildings/from-reconstruction/from-upload",
        "/buildings/{building_id}/reconstructions/from-upload",
    ):
        operation = paths[path]["post"]
        assert {"202", "204", "409"} <= operation["responses"].keys()
        header = next(
            parameter
            for parameter in operation["parameters"]
            if parameter["name"] == "Idempotency-Key"
        )
        assert header["in"] == "header"
        assert header["required"] is True
        assert header["schema"]["minLength"] == 1
    schemas = schema["components"]["schemas"]
    assert "ResumableReconstructionSubmission" not in schemas
    assert "ResumableBuildingFromReconstructionSubmission" not in schemas


def _seed_completed_upload(
    client: TestClient,
    filename: str = "scan.mp4",
    content: bytes = b"video bytes",
) -> str:
    """Create a completed upload row and its permanent video file."""

    assert isinstance(client.app, FastAPI)
    upload_id = uuid4().hex
    path = upload_file_path(UUID(upload_id), filename)
    path.parent.mkdir(parents=True)
    path.write_bytes(content)

    async def register() -> None:
        async with AsyncSession(client.app.state.upload_database) as session:
            session.add(
                UserUploads(
                    id=UUID(upload_id),
                    user_id=USER_ID,
                    filename=filename,
                    size_bytes=len(content),
                    file_path=str(path),
                    status=UploadStatus.UPLOADED,
                    uploaded_at=utc_now(),
                )
            )
            await session.commit()

    asyncio.run(register())
    return upload_id


def _submit_reconstruction(client: TestClient, building_id: UUID):
    upload_id = _seed_completed_upload(client)
    return client.post(
        f"/buildings/{building_id}/reconstructions/from-upload",
        headers={"Idempotency-Key": str(uuid4())},
        json={"upload_id": upload_id, "settings": {}},
    )


def _submit_building_from_reconstruction(client: TestClient):
    upload_id = _seed_completed_upload(client)
    return client.post(
        "/buildings/from-reconstruction/from-upload",
        headers={"Idempotency-Key": str(uuid4())},
        json={"upload_id": upload_id, "building": {}, "settings": {}},
    )


def _seed_stored_upload(
    client: TestClient,
    *,
    status: UploadStatus = UploadStatus.UPLOADED,
    user_id: UUID = USER_ID,
) -> tuple[UUID, Path]:
    upload_id = uuid4()
    path = upload_file_path(upload_id, "stored.mp4")
    path.parent.mkdir(parents=True)
    path.write_bytes(b"stored video bytes")

    async def insert() -> None:
        async with AsyncSession(client.app.state.upload_database) as session:
            session.add(
                UserUploads(
                    id=upload_id,
                    user_id=user_id,
                    filename="stored.mp4",
                    file_path=str(path),
                    size_bytes=path.stat().st_size,
                    status=status,
                    uploaded_at=utc_now() if status == UploadStatus.UPLOADED else None,
                )
            )
            await session.commit()

    asyncio.run(insert())
    return upload_id, path


def _from_upload_url(building_id: UUID, new_building: bool) -> str:
    if new_building:
        return "/buildings/from-reconstruction/from-upload"
    return f"/buildings/{building_id}/reconstructions/from-upload"


def _finish_upload(client: TestClient, upload_id: UUID):
    return client.post(
        "/tus/hooks",
        headers={TUS_HOOK_SECRET_HEADER: "test-hook-secret"},
        json={
            "Type": "pre-finish",
            "Event": {
                "HTTPRequest": {"Header": {}},
                "Upload": {
                    "ID": upload_id.hex,
                    "Size": len(b"stored video bytes"),
                    "Offset": len(b"stored video bytes"),
                    "MetaData": {"filename": "stored.mp4"},
                },
            },
        },
    )


@pytest.mark.parametrize("new_building", [False, True])
def test_pending_upload_submission_persists_without_scheduling(
    reconstruction_api: tuple[TestClient, UUID],
    monkeypatch: pytest.MonkeyPatch,
    new_building: bool,
) -> None:
    client, building_id = reconstruction_api
    upload_id, path = _seed_stored_upload(client, status=UploadStatus.PENDING)
    path.unlink()  # Pending submissions must not require completed bytes.

    async def unexpected_schedule(**kwargs: object) -> UUID:
        raise AssertionError("A pending upload must not start a workflow")

    monkeypatch.setattr(
        splat_workflow, "schedule_splat_generation_from_upload", unexpected_schedule
    )
    url = _from_upload_url(building_id, new_building)
    response = client.post(
        url,
        headers={"Idempotency-Key": str(uuid4())},
        json={
            "upload_id": str(upload_id),
            "building": {"name": "Waiting building"},
            "settings": {"ffmpeg": {"fps": 4}},
        },
    )
    assert response.status_code == 202
    body = response.json()
    row = body["reconstruction"] if new_building else body
    assert row["status"] == "waiting_for_upload"
    assert row["upload_id"] == str(upload_id)
    assert row["settings"]["ffmpeg"]["fps"] == 4
    assert row["progress"] == 0
    for field in ("prefect_workflow_id", "workspace_directory", "input_video_path"):
        assert row[field] is None
    destination = row["building_id"]
    assert client.get(f"/buildings/{destination}/reconstructions").json()["items"] == [
        row
    ]
    assert (
        client.get(
            f"/buildings/{destination}/reconstructions/{row['id']}/current-step"
        ).json()
        is None
    )
    assert (
        client.get(
            f"/buildings/{destination}/reconstructions/{row['id']}/logs"
        ).status_code
        == 409
    )


@pytest.mark.parametrize("fail_first", [False, True])
def test_completion_dispatches_all_waiting_settings_and_skips_repeated_hooks(
    reconstruction_api: tuple[TestClient, UUID],
    monkeypatch: pytest.MonkeyPatch,
    fail_first: bool,
) -> None:
    client, building_id = reconstruction_api
    upload_id, path = _seed_stored_upload(client, status=UploadStatus.PENDING)
    rows = []
    for fps in (3, 5):
        response = client.post(
            _from_upload_url(building_id, new_building=True),
            headers={"Idempotency-Key": str(uuid4())},
            json={"upload_id": str(upload_id), "settings": {"ffmpeg": {"fps": fps}}},
        )
        assert response.status_code == 202
        rows.append(response.json()["reconstruction"])

    calls = []

    async def schedule(**kwargs):
        calls.append(kwargs)
        assert kwargs["video_path"] == path.resolve()
        assert path.read_bytes() == b"stored video bytes"
        assert kwargs["owner_id"] == USER_ID
        if fail_first and kwargs["settings"].ffmpeg.fps == 3:
            raise RuntimeError("Scheduler unavailable")
        return uuid4()

    monkeypatch.setattr(
        splat_workflow, "schedule_splat_generation_from_upload", schedule
    )
    assert _finish_upload(client, upload_id).status_code == 200
    assert _finish_upload(client, upload_id).status_code == 200
    assert len(calls) == 2
    assert {call["reconstruction_id"] for call in calls} == {
        UUID(row["id"]) for row in rows
    }
    assert [call["settings"].ffmpeg.fps for call in calls] == [3, 5]
    for index, row in enumerate(rows):
        saved = client.get(
            f"/buildings/{row['building_id']}/reconstructions/{row['id']}"
        ).json()
        failed = fail_first and index == 0
        assert saved["status"] == ("failed" if failed else "scheduled")
        assert (saved["prefect_workflow_id"] is None) == failed
        if failed:
            assert saved["error_message"] == "RuntimeError: Scheduler unavailable"


@pytest.mark.parametrize("action", ["cancel", "delete", "delete_building"])
def test_waiting_reconstruction_can_be_cancelled_or_deleted_before_completion(
    reconstruction_api: tuple[TestClient, UUID],
    monkeypatch: pytest.MonkeyPatch,
    action: str,
) -> None:
    client, building_id = reconstruction_api
    upload_id, _ = _seed_stored_upload(client, status=UploadStatus.PENDING)
    row = client.post(
        _from_upload_url(building_id, False),
        headers={"Idempotency-Key": str(uuid4())},
        json={"upload_id": str(upload_id)},
    ).json()
    url = f"/buildings/{building_id}/reconstructions/{row['id']}"

    async def unexpected_call(*args: object, **kwargs: object):
        pytest.fail("Waiting reconstructions must not contact Prefect")

    monkeypatch.setattr(workflow_common, "cancel_workflow", unexpected_call)
    monkeypatch.setattr(
        splat_workflow, "schedule_splat_generation_from_upload", unexpected_call
    )
    if action == "cancel":
        response = client.post(f"{url}/cancel")
        assert response.status_code == 202
        assert response.json()["status"] == "cancelled"
        assert response.json()["prefect_workflow_id"] is None
    else:
        target = f"/buildings/{building_id}" if action == "delete_building" else url
        assert client.delete(target).status_code == 204
        assert client.delete(url).status_code == 204

        async def check_retained_rows() -> None:
            async with AsyncSession(client.app.state.upload_database) as session:
                building = await session.get(Building, building_id)
                deleted = await session.get(Reconstruction, UUID(row["id"]))
                assert building is not None
                assert deleted is not None
                assert deleted.deleted_at is not None
                if action == "delete_building":
                    assert building.deleted_at == deleted.deleted_at
                else:
                    assert building.deleted_at is None

        asyncio.run(check_retained_rows())
    assert _finish_upload(client, upload_id).status_code == 200
    if action == "cancel":
        assert client.get(url).json()["status"] == "cancelled"
    else:
        assert client.get(url).status_code == 404


def test_cancel_refreshes_when_completion_claimed_the_waiting_row(
    reconstruction_api: tuple[TestClient, UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, building_id = reconstruction_api
    upload_id, _ = _seed_stored_upload(client, status=UploadStatus.PENDING)
    row = client.post(
        _from_upload_url(building_id, False),
        headers={"Idempotency-Key": str(uuid4())},
        json={"upload_id": str(upload_id)},
    ).json()
    original_cancel = ReconstructionService.cancel
    cancelled_workflows = []

    async def complete_before_cancel(service, reconstruction_id):
        from api.services.uploads import UserUploadsService

        await UserUploadsService(service._session).complete(upload_id)
        return await original_cancel(service, reconstruction_id)

    async def cancel_workflow(workflow_id):
        cancelled_workflows.append(workflow_id)

    monkeypatch.setattr(ReconstructionService, "cancel", complete_before_cancel)
    monkeypatch.setattr(workflow_common, "cancel_workflow", cancel_workflow)
    response = client.post(
        f"/buildings/{building_id}/reconstructions/{row['id']}/cancel"
    )
    assert response.status_code == 202
    assert response.json()["status"] == "cancelling"
    assert cancelled_workflows == [WORKFLOW_ID]


def test_completion_dispatch_database_error_keeps_hook_failure_response(
    reconstruction_api: tuple[TestClient, UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, building_id = reconstruction_api
    upload_id, _ = _seed_stored_upload(client, status=UploadStatus.PENDING)
    row = client.post(
        _from_upload_url(building_id, False),
        headers={"Idempotency-Key": str(uuid4())},
        json={"upload_id": str(upload_id)},
    ).json()

    async def fail_claim(*args, **kwargs):
        raise OperationalError("UPDATE", {}, RuntimeError("Database unavailable"))

    with monkeypatch.context() as patches:
        patches.setattr(ReconstructionService, "_get_for_update", fail_claim)
        response = _finish_upload(client, upload_id)
    assert response.status_code == 500
    url = f"/buildings/{building_id}/reconstructions/{row['id']}"
    assert client.get(url).json()["status"] == "waiting_for_upload"
    assert _finish_upload(client, upload_id).status_code == 200
    assert client.get(url).json()["status"] == "scheduled"


def test_completion_commit_failure_rolls_back_and_can_be_retried(
    reconstruction_api: tuple[TestClient, UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, building_id = reconstruction_api
    upload_id, _ = _seed_stored_upload(client, status=UploadStatus.PENDING)
    row = client.post(
        _from_upload_url(building_id, False),
        headers={"Idempotency-Key": str(uuid4())},
        json={"upload_id": str(upload_id)},
    ).json()
    original_commit = AsyncSession.commit
    failed_commit = False

    async def fail_scheduled_commit_once(session: AsyncSession) -> None:
        nonlocal failed_commit
        if not failed_commit and any(
            isinstance(item, Reconstruction)
            and item.status == ReconstructionStatus.SCHEDULED
            for item in session.identity_map.values()
        ):
            failed_commit = True
            raise OperationalError(
                "COMMIT", {}, RuntimeError("Scheduling persistence unavailable")
            )
        await original_commit(session)

    with monkeypatch.context() as patches:
        patches.setattr(AsyncSession, "commit", fail_scheduled_commit_once)
        assert _finish_upload(client, upload_id).status_code == 500
    assert failed_commit
    url = f"/buildings/{building_id}/reconstructions/{row['id']}"
    saved = client.get(url).json()
    assert saved["status"] == "waiting_for_upload"
    assert saved["prefect_workflow_id"] is None
    assert saved["workspace_directory"] is None
    assert _finish_upload(client, upload_id).status_code == 200
    assert client.get(url).json()["status"] == "scheduled"


@pytest.mark.parametrize("new_building", [False, True])
def test_reconstruction_from_stored_upload_is_reusable(
    reconstruction_api: tuple[TestClient, UUID],
    monkeypatch: pytest.MonkeyPatch,
    new_building: bool,
) -> None:
    client, building_id = reconstruction_api
    upload_id, path = _seed_stored_upload(client)
    scheduled: list[dict] = []

    async def schedule(**kwargs: object) -> UUID:
        scheduled.append(kwargs)
        return uuid4()

    monkeypatch.setattr(
        splat_workflow, "schedule_splat_generation_from_upload", schedule
    )
    results = []
    for _ in range(2):
        response = client.post(
            _from_upload_url(building_id, new_building),
            headers={"Idempotency-Key": str(uuid4())},
            json={
                "upload_id": str(upload_id),
                "building": {"name": "From stored video"},
                "settings": {"ffmpeg": {"fps": 4}},
            },
        )
        assert response.status_code == 202
        result = response.json()
        reconstruction = result["reconstruction"] if new_building else result
        assert reconstruction["status"] == "scheduled"
        assert reconstruction["settings"]["ffmpeg"]["fps"] == 4
        if new_building:
            assert result["building"]["name"] == "From stored video"
        else:
            assert reconstruction["building_id"] == str(building_id)
        results.append(reconstruction)

    assert results[0]["id"] != results[1]["id"]
    assert (
        results[0]["input_video_path"]
        == results[1]["input_video_path"]
        == str(path.resolve())
    )
    assert results[0]["workspace_directory"] != results[1]["workspace_directory"]
    assert len(scheduled) == 2
    for call in scheduled:
        assert call["video_path"] == path.resolve()
        assert call["owner_id"] == USER_ID
    assert path.read_bytes() == b"stored video bytes"


@pytest.mark.parametrize("new_building", [False, True])
@pytest.mark.parametrize(
    ("case", "expected_status"),
    [
        ("unknown", 404),
        ("foreign", 404),
        ("foreign_pending", 404),
        ("failed", 409),
        ("missing_file", 503),
        ("invalid_id", 422),
        ("invalid_settings", 422),
        ("unauthenticated", 401),
    ],
)
def test_reconstruction_from_upload_rejects_before_creating_rows(
    reconstruction_api: tuple[TestClient, UUID],
    new_building: bool,
    case: str,
    expected_status: int,
) -> None:
    client, building_id = reconstruction_api
    upload_id, path = _seed_stored_upload(
        client,
        user_id=OTHER_USER_ID if case in {"foreign", "foreign_pending"} else USER_ID,
        status=UploadStatus.PENDING
        if case == "foreign_pending"
        else UploadStatus.FAILED
        if case == "failed"
        else UploadStatus.UPLOADED,
    )
    payload: dict = {"upload_id": str(upload_id)}
    if case == "unknown":
        payload["upload_id"] = str(uuid4())
    elif case == "invalid_id":
        payload["upload_id"] = "invalid"
    elif case == "invalid_settings":
        payload["settings"] = {"ffmpeg": {"fps": 0}}
    elif case == "missing_file":
        path.unlink()
    elif case == "unauthenticated":
        client.app.dependency_overrides.pop(require_user)

    response = client.post(
        _from_upload_url(building_id, new_building),
        headers={"Idempotency-Key": str(uuid4())},
        json=payload,
    )
    assert response.status_code == expected_status

    async def assert_no_rows() -> None:
        async with AsyncSession(client.app.state.upload_database) as session:
            assert list((await session.exec(select(Reconstruction))).all()) == []
            assert len((await session.exec(select(Building))).all()) == 1
            assert not (await session.exec(select(IdempotencyRecords))).all()

    asyncio.run(assert_no_rows())


def test_reconstruction_from_upload_rejects_foreign_building(
    reconstruction_api: tuple[TestClient, UUID],
) -> None:
    client, building_id = reconstruction_api
    upload_id, _ = _seed_stored_upload(client, user_id=OTHER_USER_ID)
    client.app.dependency_overrides[require_user] = lambda: User(
        id=OTHER_USER_ID,
        keycloak_sub="subject-2",
    )
    response = client.post(
        _from_upload_url(building_id, False),
        headers={"Idempotency-Key": str(uuid4())},
        json={"upload_id": str(upload_id)},
    )
    assert response.status_code == 404


@pytest.mark.parametrize("new_building", [False, True])
def test_reconstruction_from_upload_retains_rows_on_scheduling_failure(
    reconstruction_api: tuple[TestClient, UUID],
    monkeypatch: pytest.MonkeyPatch,
    new_building: bool,
) -> None:
    client, building_id = reconstruction_api
    upload_id, path = _seed_stored_upload(client)

    async def fail_schedule(**kwargs: object) -> UUID:
        raise OSError("Scheduler unavailable")

    monkeypatch.setattr(
        splat_workflow, "schedule_splat_generation_from_upload", fail_schedule
    )
    response = client.post(
        _from_upload_url(building_id, new_building),
        headers={"Idempotency-Key": str(uuid4())},
        json={"upload_id": str(upload_id)},
    )
    assert response.status_code == 503
    detail = response.json()["detail"]
    destination = detail["building_id"] if new_building else str(building_id)
    reconstruction = client.get(
        f"/buildings/{destination}/reconstructions/{detail['reconstruction_id']}"
    )
    assert reconstruction.status_code == 200
    assert reconstruction.json()["status"] == "failed"
    assert path.read_bytes() == b"stored video bytes"


@pytest.mark.parametrize("new_building", [False, True])
@pytest.mark.parametrize("outcome", ["pending", "scheduled", "scheduling_failed"])
def test_accepted_reconstruction_replays_without_creating_or_scheduling_again(
    reconstruction_api: tuple[TestClient, UUID],
    monkeypatch: pytest.MonkeyPatch,
    new_building: bool,
    outcome: str,
) -> None:
    client, building_id = reconstruction_api
    upload_id, path = _seed_stored_upload(
        client,
        status=UploadStatus.PENDING if outcome == "pending" else UploadStatus.UPLOADED,
    )
    schedule = AsyncMock(
        return_value=WORKFLOW_ID,
        side_effect=OSError("Scheduler unavailable")
        if outcome == "scheduling_failed"
        else None,
    )
    monkeypatch.setattr(
        splat_workflow, "schedule_splat_generation_from_upload", schedule
    )
    key = str(uuid4())
    url = _from_upload_url(building_id, new_building)
    headers = {"Idempotency-Key": key}
    payload = {"upload_id": str(upload_id)}

    original = client.post(url, headers=headers, json=payload)
    assert original.status_code == (503 if outcome == "scheduling_failed" else 202)
    # A replay must acknowledge acceptance even if the source is no longer
    # available, without revalidating it or depending on the original response.
    path.unlink()
    replay = client.post(url, headers=headers, json=payload)
    assert replay.status_code == 204
    assert replay.content == b""
    assert schedule.await_count == (0 if outcome == "pending" else 1)

    async def assert_rows() -> None:
        async with AsyncSession(client.app.state.upload_database) as session:
            assert len((await session.exec(select(Building))).all()) == (
                2 if new_building else 1
            )
            assert len((await session.exec(select(Reconstruction))).all()) == 1
            records = (await session.exec(select(IdempotencyRecords))).all()
            assert len(records) == 1
            assert records[0].owner_id == USER_ID
            assert records[0].idempotency_key == key
            assert records[0].status == IdempotencyStatus.COMPLETED

    asyncio.run(assert_rows())


@pytest.mark.parametrize("new_building", [False, True])
@pytest.mark.parametrize("failure", ["creation", "commit"])
def test_failed_acceptance_rolls_back_resources_and_allows_same_key_retry(
    reconstruction_api: tuple[TestClient, UUID],
    monkeypatch: pytest.MonkeyPatch,
    new_building: bool,
    failure: str,
) -> None:
    client, building_id = reconstruction_api
    upload_id, _ = _seed_stored_upload(client, status=UploadStatus.PENDING)
    url = _from_upload_url(building_id, new_building)
    headers = {"Idempotency-Key": str(uuid4())}
    payload = {"upload_id": str(upload_id)}
    original_add = ReconstructionService.add_from_upload
    original_commit = AsyncSession.commit

    async def fail_after_creation(service, **kwargs):
        await original_add(service, **kwargs)
        raise OperationalError("INSERT", {}, RuntimeError("Database unavailable"))

    async def fail_acceptance_commit(session):
        if any(
            isinstance(row, IdempotencyRecords)
            and row.status == IdempotencyStatus.COMPLETED
            for row in session.identity_map.values()
        ):
            raise OperationalError("COMMIT", {}, RuntimeError("Database unavailable"))
        await original_commit(session)

    with monkeypatch.context() as patches:
        if failure == "creation":
            patches.setattr(
                ReconstructionService, "add_from_upload", fail_after_creation
            )
        else:
            patches.setattr(AsyncSession, "commit", fail_acceptance_commit)
        response = client.post(url, headers=headers, json=payload)
    assert response.status_code == 503

    async def assert_rolled_back() -> None:
        async with AsyncSession(client.app.state.upload_database) as session:
            assert len((await session.exec(select(Building))).all()) == 1
            assert not (await session.exec(select(Reconstruction))).all()
            assert not (await session.exec(select(IdempotencyRecords))).all()

    asyncio.run(assert_rolled_back())
    assert client.post(url, headers=headers, json=payload).status_code == 202
    assert client.post(url, headers=headers, json=payload).status_code == 204


@pytest.mark.parametrize("new_building", [False, True])
def test_in_progress_reconstruction_returns_retryable_conflict(
    reconstruction_api: tuple[TestClient, UUID],
    monkeypatch: pytest.MonkeyPatch,
    new_building: bool,
) -> None:
    client, building_id = reconstruction_api
    monkeypatch.setattr(IdempotencyService, "_try_lock", AsyncMock(return_value=False))
    response = client.post(
        _from_upload_url(building_id, new_building),
        headers={"Idempotency-Key": str(uuid4())},
        json={"upload_id": str(uuid4())},
    )
    assert response.status_code == 409
    assert response.json() == {"detail": {"code": "idempotency_in_progress"}}
    assert response.headers["Retry-After"] == "1"


@pytest.mark.parametrize("new_building", [False, True])
@pytest.mark.parametrize("key", [None, ""])
def test_reconstruction_requires_nonempty_idempotency_key(
    reconstruction_api: tuple[TestClient, UUID],
    new_building: bool,
    key: str | None,
) -> None:
    client, building_id = reconstruction_api
    response = client.post(
        _from_upload_url(building_id, new_building),
        headers={} if key is None else {"Idempotency-Key": key},
        json={"upload_id": str(uuid4())},
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["header", "Idempotency-Key"]


def test_reconstructions_keep_serving_source_after_upload_metadata_is_deleted(
    reconstruction_api: tuple[TestClient, UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, building_id = reconstruction_api
    monkeypatch.setattr(
        splat_workflow,
        "schedule_splat_generation_from_upload",
        AsyncMock(side_effect=[uuid4(), uuid4()]),
    )
    upload_id, source = _seed_stored_upload(client)
    rows = []
    for _ in range(2):
        response = client.post(
            _from_upload_url(building_id, False),
            headers={"Idempotency-Key": str(uuid4())},
            json={"upload_id": str(upload_id)},
        )
        assert response.status_code == 202
        rows.append(response.json())

    assert client.delete(f"/uploads/{upload_id}").status_code == 204
    assert client.get(f"/uploads/{upload_id}").status_code == 404
    assert _finish_upload(client, upload_id).status_code == 404
    for row in rows:
        response = client.get(_asset_url(UUID(row["id"]), "video"))
        assert response.status_code == 200
        assert response.content == source.read_bytes()

    first_workspace = Path(rows[0]["workspace_directory"])
    first_workspace.mkdir(parents=True)
    (first_workspace / "splat.ply").write_bytes(b"generated splat")
    _set_artifact_path(
        client,
        UUID(rows[0]["id"]),
        "splat",
        first_workspace / "splat.ply",
        status=ReconstructionStatus.COMPLETED,
    )
    assert (
        client.delete(
            f"/buildings/{building_id}/reconstructions/{rows[0]['id']}"
        ).status_code
        == 204
    )
    assert not first_workspace.exists()
    assert source.read_bytes() == b"stored video bytes"
    assert client.get(_asset_url(UUID(rows[1]["id"]), "video")).status_code == 200


def test_nested_reconstruction_routes_create_list_and_get(
    reconstruction_api: tuple[TestClient, UUID],
) -> None:
    client, building_id = reconstruction_api
    response = _submit_reconstruction(client, building_id)

    assert response.status_code == 202
    created = response.json()
    reconstruction_id = created["id"]
    assert created["building_id"] == str(building_id)
    assert created["prefect_workflow_id"] == str(WORKFLOW_ID)
    assert created["status"] == "scheduled"
    assert created["progress"] == 0.0
    assert created["settings"]["ffmpeg"]["fps"] == 2.0
    assert created["workspace_directory"] is not None
    assert created["input_video_path"] is not None

    listed = client.get(f"/buildings/{building_id}/reconstructions")
    assert listed.status_code == 200
    assert listed.json()["items"] == [created]

    fetched = client.get(
        f"/buildings/{building_id}/reconstructions/{reconstruction_id}"
    )
    assert fetched.status_code == 200
    assert fetched.json() == created


def test_nested_reconstruction_routes_sorting(
    reconstruction_api: tuple[TestClient, UUID],
) -> None:
    client, building_id = reconstruction_api
    timestamp = datetime(2026, 9, 8, tzinfo=UTC)
    ids = [UUID(int=30), UUID(int=10), UUID(int=20)]

    async def insert() -> None:
        async for session in client.app.dependency_overrides[get_session]():
            session.add_all(
                [
                    Reconstruction(
                        id=id_,
                        building_id=building_id,
                        settings=SplatGenerationWorkflowSettings().model_dump(
                            mode="json"
                        ),
                        created_at=timestamp - timedelta(days=1)
                        if index == 0
                        else timestamp,
                    )
                    for index, id_ in enumerate(ids)
                ]
            )
            await session.commit()

    asyncio.run(insert())
    url = f"/buildings/{building_id}/reconstructions"
    ascending = [str(id_) for id_ in ids]
    for suffix, expected in [
        ("", ascending[::-1]),
        ("?sort_order=desc", ascending[::-1]),
        ("?sort_order=asc", ascending),
    ]:
        response = client.get(url + suffix)
        assert response.status_code == 200
        assert [row["id"] for row in response.json()["items"]] == expected
    page = client.get(url + "?sort_order=asc&offset=1&limit=1")
    assert [row["id"] for row in page.json()["items"]] == [ascending[1]]
    assert client.get(url + "?sort_order=invalid").status_code == 422


@pytest.mark.parametrize("count", [0, 1, 20, 21, 40, 101])
def test_reconstruction_pages_report_total(
    reconstruction_api: tuple[TestClient, UUID],
    count: int,
) -> None:
    client, building_id = reconstruction_api

    async def insert() -> None:
        async for session in client.app.dependency_overrides[get_session]():
            settings = SplatGenerationWorkflowSettings().model_dump(mode="json")
            session.add_all(
                [
                    Reconstruction(building_id=building_id, settings=settings)
                    for _ in range(count)
                ]
            )
            await session.commit()

    asyncio.run(insert())
    for limit in (20, 100):
        for offset in sorted({0, limit, count, count + 1}):
            response = client.get(
                f"/buildings/{building_id}/reconstructions",
                params={"offset": offset, "limit": limit},
            )
            assert response.status_code == 200
            page = response.json()
            assert set(page) == {"items", "total"}
            assert page["total"] == count
            assert len(page["items"]) == min(limit, max(0, count - offset))


def _set_artifact_path(
    client: TestClient,
    reconstruction_id: UUID,
    artifact: str,
    path: Path | None,
    *,
    status: ReconstructionStatus | None = None,
) -> None:
    async def update() -> None:
        async for session in client.app.dependency_overrides[get_session]():
            reconstruction = await session.get(Reconstruction, reconstruction_id)
            assert reconstruction is not None
            field = "input_video_path" if artifact == "video" else "splat_path"
            setattr(reconstruction, field, str(path) if path is not None else None)
            if status is not None:
                reconstruction.status = status
                reconstruction.progress = (
                    1.0 if status == ReconstructionStatus.COMPLETED else 0.95
                )
            await session.commit()

    assert client.portal is not None
    client.portal.call(update)


_ASSET_NOT_FOUND_DETAILS = {
    "video": "Reconstruction video not found",
    "splat": "Reconstruction splat not found",
    "point-cloud": "Reconstruction point cloud not found",
}

_ASSET_MEDIA_TYPES = {
    "video": "video/mp4",
    "splat": "application/octet-stream",
    "point-cloud": "application/octet-stream",
}


@pytest.fixture(params=["video", "splat", "point-cloud"])
def reconstruction_asset(
    request: pytest.FixtureRequest,
    reconstruction_api: tuple[TestClient, UUID],
) -> tuple[TestClient, UUID, str, Path]:
    client, building_id = reconstruction_api
    created = _submit_reconstruction(client, building_id).json()
    reconstruction_id = UUID(created["id"])
    artifact = request.param
    if artifact == "video":
        path = Path(created["input_video_path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"video bytes")
    else:
        splat_path = Path(created["workspace_directory"]) / "splat.ply"
        splat_path.parent.mkdir(parents=True)
        splat_path.write_bytes(b"ply\nformat binary_little_endian 1.0\nend_header\n")
        splat_path.with_name(POINT_CLOUD_BINARY_FILENAME).write_bytes(
            b"\x00\x00\x80?" * 4
        )
        splat_path.with_name(POINT_CLOUD_META_FILENAME).write_bytes(b'{"count": 0}')
        path = {
            "splat": splat_path,
            "point-cloud": splat_path.with_name(POINT_CLOUD_BINARY_FILENAME),
        }[artifact]
        _set_artifact_path(
            client,
            reconstruction_id,
            artifact,
            splat_path,
            status=ReconstructionStatus.COMPLETED,
        )
    return client, reconstruction_id, artifact, path


def _asset_url(reconstruction_id: UUID, artifact: str) -> str:
    return f"/buildings/{BUILDING_ID}/reconstructions/{reconstruction_id}/{artifact}"


def test_reconstruction_assets_serve_inline_bytes_when_available(
    reconstruction_asset: tuple[TestClient, UUID, str, Path],
) -> None:
    client, reconstruction_id, artifact, path = reconstruction_asset
    response = client.get(_asset_url(reconstruction_id, artifact))

    assert response.status_code == 200
    assert response.content == path.read_bytes()
    assert response.headers["content-type"] == _ASSET_MEDIA_TYPES[artifact]
    assert response.headers["content-disposition"] == f'inline; filename="{path.name}"'
    assert response.headers["content-length"] == str(path.stat().st_size)
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["accept-ranges"] == "bytes"


@pytest.mark.parametrize(
    "reconstruction_asset",
    ["splat", "point-cloud"],
    indirect=True,
)
@pytest.mark.parametrize(
    "stored_file_exists, local_file_exists",
    [(False, True), (True, True), (True, False)],
)
def test_reconstruction_assets_use_local_storage_with_foreign_stored_paths(
    reconstruction_asset: tuple[TestClient, UUID, str, Path],
    tmp_path: Path,
    stored_file_exists: bool,
    local_file_exists: bool,
) -> None:
    client, reconstruction_id, artifact, path = reconstruction_asset
    stored_splat_path = (
        tmp_path / "foreign-mount" / "workflows" / reconstruction_id.hex / "splat.ply"
    )
    if stored_file_exists:
        stored_splat_path.parent.mkdir(parents=True)
        for filename in (
            "splat.ply",
            POINT_CLOUD_BINARY_FILENAME,
            POINT_CLOUD_META_FILENAME,
        ):
            stored_splat_path.with_name(filename).write_bytes(b"must not be served")
    if not local_file_exists:
        for local_path in path.parent.iterdir():
            local_path.unlink()
    _set_artifact_path(client, reconstruction_id, artifact, stored_splat_path)

    response = client.get(_asset_url(reconstruction_id, artifact))

    if local_file_exists:
        assert response.status_code == 200
        assert response.content == path.read_bytes()
    else:
        assert response.status_code == 404
        assert response.json() == {"detail": "File not found"}
    reconstruction = client.get(
        f"/buildings/{BUILDING_ID}/reconstructions/{reconstruction_id}"
    ).json()
    assert reconstruction["splat_path"] == str(stored_splat_path)


@pytest.mark.parametrize(
    "status",
    [
        state
        for state in ReconstructionStatus
        if state != ReconstructionStatus.COMPLETED
    ],
)
def test_unfinished_reconstructions_serve_video_but_not_splat(
    reconstruction_asset: tuple[TestClient, UUID, str, Path],
    status: ReconstructionStatus,
) -> None:
    client, reconstruction_id, artifact, path = reconstruction_asset
    _set_artifact_path(client, reconstruction_id, artifact, path, status=status)

    response = client.get(_asset_url(reconstruction_id, artifact))

    if artifact == "video":
        assert response.status_code == 200
        assert response.content == path.read_bytes()
    else:
        # A path recorded at 95% and a physical file do not publish an artifact.
        assert response.status_code == 404
        assert response.json() == {"detail": _ASSET_NOT_FOUND_DETAILS[artifact]}


@pytest.mark.parametrize(
    "suffix, media_type",
    [
        (".mov", "video/quicktime"),
        (".unknown", "application/octet-stream"),
        (".html", "application/octet-stream"),
    ],
)
def test_reconstruction_video_infers_media_type(
    reconstruction_api: tuple[TestClient, UUID],
    suffix: str,
    media_type: str,
) -> None:
    client, building_id = reconstruction_api
    created = _submit_reconstruction(client, building_id).json()
    reconstruction_id = UUID(created["id"])
    path = Path(created["input_video_path"]).with_suffix(suffix)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"video bytes")
    _set_artifact_path(client, reconstruction_id, "video", path)

    response = client.get(_asset_url(reconstruction_id, "video"))

    assert response.status_code == 200
    assert response.headers["content-type"] == media_type


def test_reconstruction_assets_support_byte_ranges(
    reconstruction_asset: tuple[TestClient, UUID, str, Path],
) -> None:
    client, reconstruction_id, artifact, path = reconstruction_asset
    url = _asset_url(reconstruction_id, artifact)
    content = path.read_bytes()

    response = client.get(url, headers={"Range": "bytes=1-4"})
    assert response.status_code == 206
    assert response.content == content[1:5]
    assert response.headers["content-range"] == f"bytes 1-4/{len(content)}"
    assert response.headers["content-length"] == "4"

    response = client.get(url, headers={"Range": f"bytes={len(content)}-"})
    assert response.status_code == 416
    assert response.headers["content-range"] == f"bytes */{len(content)}"


@pytest.mark.parametrize(
    "case",
    [
        "unset",
        "missing",
        "directory",
        "outside",
        "sibling",
        "symlink",
        "storage_root_symlink",
    ],
)
def test_reconstruction_assets_enforce_local_file_boundaries(
    reconstruction_asset: tuple[TestClient, UUID, str, Path],
    tmp_path: Path,
    case: str,
) -> None:
    path: Path | None
    client, reconstruction_id, artifact, path = reconstruction_asset
    if case == "unset":
        path = None
    elif case == "missing":
        path.unlink()
    elif case == "directory":
        path.unlink()
        path.mkdir()
    elif case in {"outside", "sibling", "symlink"}:
        outside = tmp_path / ("outside" if case != "sibling" else uuid4().hex)
        outside.mkdir()
        target = outside / "secret.bin"
        target.write_bytes(b"must not be served")
        if case == "symlink":
            path.unlink()
            path.symlink_to(target)
        elif case == "outside":
            # Keep '..' in the stored path to exercise normalization too.
            path = tmp_path / reconstruction_id.hex / ".." / "outside" / target.name
        else:
            path = target
    elif case == "storage_root_symlink":
        storage_root = (
            config.DATA_PATH / "uploads"
            if artifact == "video"
            else tmp_path / reconstruction_id.hex
        )
        moved = tmp_path / "moved"
        storage_root.rename(moved)
        storage_root.symlink_to(moved, target_is_directory=True)
    _set_artifact_path(client, reconstruction_id, artifact, path)

    response = client.get(_asset_url(reconstruction_id, artifact))

    if artifact != "video" and case in {"outside", "sibling"}:
        local_path = reconstruction_asset[3]
        assert response.status_code == 200
        assert response.content == local_path.read_bytes()
        return

    assert response.status_code == 404
    assert response.json() == {
        "detail": (
            _ASSET_NOT_FOUND_DETAILS[artifact] if case == "unset" else "File not found"
        )
    }


def test_reconstruction_assets_require_authentication_and_ownership(
    reconstruction_asset: tuple[TestClient, UUID, str, Path],
) -> None:
    client, reconstruction_id, artifact, _ = reconstruction_asset
    url = _asset_url(reconstruction_id, artifact)
    original = client.app.dependency_overrides.pop(require_user)
    try:
        assert client.get(url).status_code == 401
        client.app.dependency_overrides[require_user] = lambda: User(
            id=OTHER_USER_ID,
            keycloak_sub="subject-2",
            terms_accepted_version=config.TERMS_VERSION,
        )
        assert client.get(url).status_code == 404
    finally:
        client.app.dependency_overrides[require_user] = original

    other_building = client.post("/buildings", json={"name": "Other"}).json()
    wrong_parent = url.replace(str(BUILDING_ID), other_building["id"])
    assert client.get(wrong_parent).status_code == 404
    assert client.get(_asset_url(uuid4(), artifact)).status_code == 404


@pytest.mark.parametrize("operation", ["resolve", "stat", "open"])
@pytest.mark.parametrize("error_number", [errno.EACCES, errno.EIO])
def test_reconstruction_assets_map_storage_failures_to_503(
    reconstruction_asset: tuple[TestClient, UUID, str, Path],
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
    error_number: int,
) -> None:
    client, reconstruction_id, artifact, path = reconstruction_asset
    original = getattr(Path, operation)

    def fail_access(self: Path, *args: object, **kwargs: object):
        if self == path:
            raise OSError(error_number, f"Cannot access {path}")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, operation, fail_access)
    response = client.get(_asset_url(reconstruction_id, artifact))

    assert response.status_code == 503
    assert response.json() == {"detail": "File storage is unavailable"}


@pytest.mark.parametrize(
    "error_type, expected_status",
    [
        (PermissionError, 503),
        (OSError, 503),
        (FileNotFoundError, 404),
        (NotADirectoryError, 404),
        (ValueError, 404),
        (RuntimeError, 404),
    ],
)
def test_reconstruction_assets_map_storage_root_resolution_failures(
    reconstruction_asset: tuple[TestClient, UUID, str, Path],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    error_type: type[Exception],
    expected_status: int,
) -> None:
    client, reconstruction_id, artifact, _ = reconstruction_asset
    storage_root = (
        config.DATA_PATH
        if artifact == "video"
        else workflow_common.WORKFLOW_DATA_DIRECTORY
    )
    original_resolve = Path.resolve

    def fail_resolve(self: Path, strict: bool = False) -> Path:
        if self == storage_root:
            raise error_type(f"Cannot resolve {storage_root}")
        return original_resolve(self, strict=strict)

    monkeypatch.setattr(Path, "resolve", fail_resolve)
    response = client.get(_asset_url(reconstruction_id, artifact))

    assert response.status_code == expected_status
    assert response.json() == {
        "detail": (
            "File storage is unavailable"
            if expected_status == 503
            else "File not found"
        )
    }
    if expected_status == 503:
        storage_logs = [
            record for record in caplog.records if record.name == "api.utils.responses"
        ]
        assert len(storage_logs) == 1
        assert str(storage_root) in storage_logs[0].getMessage()
        assert storage_logs[0].exc_info is not None


def test_reconstruction_assets_map_database_failures_to_503(
    reconstruction_asset: tuple[TestClient, UUID, str, Path],
) -> None:
    client, reconstruction_id, artifact, _ = reconstruction_asset

    class FailingReconstructionService(ReconstructionService):
        def __init__(self) -> None:
            pass

        async def get(self, reconstruction_id: UUID, *, building_id: UUID):
            raise OperationalError("SELECT", {}, RuntimeError("offline"))

    client.app.dependency_overrides[reconstruction_views.get_reconstruction_service] = (
        FailingReconstructionService
    )
    response = client.get(_asset_url(reconstruction_id, artifact))

    assert response.status_code == 503
    assert response.json() == {"detail": "Reconstruction database is unavailable"}


def _completed_reconstruction_with_splat(
    client: TestClient,
    building_id: UUID,
) -> tuple[UUID, Path]:
    """A COMPLETED reconstruction whose splat.ply is readable by plyfile."""
    from test_point_cloud import _make_splat_arrays, _write_splat_ply

    created = _submit_reconstruction(client, building_id).json()
    reconstruction_id = UUID(created["id"])
    splat_path = Path(created["workspace_directory"]) / "splat.ply"
    splat_path.parent.mkdir(parents=True)
    means, scales, opacities = _make_splat_arrays()
    _write_splat_ply(splat_path, means, scales, opacities)
    _set_artifact_path(
        client,
        reconstruction_id,
        "splat",
        splat_path,
        status=ReconstructionStatus.COMPLETED,
    )
    return reconstruction_id, splat_path


def _fake_point_cloud_colmap(monkeypatch: pytest.MonkeyPatch) -> None:
    from test_point_cloud import _fake_geometric_data

    fake = lambda sparse_dir: _fake_geometric_data()
    monkeypatch.setattr(
        "api.lib.compute.colmap_geometric_data.colmap_compute_geometric_data", fake
    )


def _create_sparse_model(splat_path: Path) -> None:
    (splat_path.parent / "colmap" / "sparse" / "0").mkdir(parents=True)


@pytest.mark.parametrize("foreign_stored_path", [False, True])
def test_missing_point_cloud_artifacts_are_generated_on_request(
    reconstruction_api: tuple[TestClient, UUID],
    monkeypatch: pytest.MonkeyPatch,
    foreign_stored_path: bool,
) -> None:
    client, building_id = reconstruction_api
    reconstruction_id, splat_path = _completed_reconstruction_with_splat(
        client,
        building_id,
    )
    monkeypatch.setattr(config, "PLAN_POINT_KEEP_FRACTION", 0.5)
    _fake_point_cloud_colmap(monkeypatch)
    _create_sparse_model(splat_path)
    if foreign_stored_path:
        _set_artifact_path(
            client,
            reconstruction_id,
            "splat",
            Path("/foreign-mount/workflows") / reconstruction_id.hex / "splat.ply",
        )
    calls: list[tuple[Path, Path]] = []
    original = point_cloud_compute.generate_plan_point_cloud

    def recording_generate(splat_path: Path, colmap_directory: Path) -> None:
        calls.append((splat_path, colmap_directory))
        original(splat_path, colmap_directory)

    monkeypatch.setattr(
        point_cloud_compute, "generate_plan_point_cloud", recording_generate
    )
    url = f"/buildings/{BUILDING_ID}/reconstructions/{reconstruction_id}"

    binary_response = client.get(f"{url}/point-cloud")
    view_response = client.get(f"{url}/view-params")

    assert calls == [(splat_path, splat_path.parent / "colmap")]
    assert binary_response.status_code == 200
    assert binary_response.headers["content-type"] == "application/octet-stream"
    binary_path = splat_path.with_name(POINT_CLOUD_BINARY_FILENAME)
    meta_path = splat_path.with_name(POINT_CLOUD_META_FILENAME)
    assert binary_response.content == binary_path.read_bytes()
    meta = json.loads(meta_path.read_text())
    assert sorted(item.name for item in splat_path.parent.iterdir()) == sorted(
        ["colmap", "splat.ply", POINT_CLOUD_BINARY_FILENAME, POINT_CLOUD_META_FILENAME]
    )

    # The view params are the baked plan frame, so the response is the meta.
    assert view_response.status_code == 200
    assert view_response.json() == meta
    assert meta["radius"] == pytest.approx(2.0)
    assert meta["scale"] == pytest.approx(170.0 * 0.9 / 3.0)
    baked = np.frombuffer(binary_path.read_bytes(), dtype="<f4").reshape(-1, 3)
    expected = (
        np.array([[1.0, 2.0, 2.0], [-4.0, 0.5, 2.0]])
        @ np.array(meta["matrix"])[:3, :3].T
        + np.array(meta["matrix"])[:3, 3]
    )
    np.testing.assert_allclose(baked, expected, atol=1e-5)
    assert len(baked) == 2


def test_view_params_require_a_completed_splat(
    reconstruction_api: tuple[TestClient, UUID],
) -> None:
    client, building_id = reconstruction_api

    created = _submit_reconstruction(client, building_id).json()

    response = client.get(
        f"/buildings/{BUILDING_ID}/reconstructions/{created['id']}/view-params"
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Reconstruction view parameters not found"}


def test_view_params_require_a_colmap_model(
    reconstruction_api: tuple[TestClient, UUID],
) -> None:
    client, building_id = reconstruction_api
    reconstruction_id, _ = _completed_reconstruction_with_splat(client, building_id)

    response = client.get(
        f"/buildings/{BUILDING_ID}/reconstructions/{reconstruction_id}/view-params"
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "COLMAP sparse reconstruction not found"}


def test_view_params_are_not_found_when_generation_fails(
    reconstruction_api: tuple[TestClient, UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, building_id = reconstruction_api
    reconstruction_id, splat_path = _completed_reconstruction_with_splat(
        client,
        building_id,
    )
    _fake_point_cloud_colmap(monkeypatch)
    _create_sparse_model(splat_path)

    def fail(splat_path: Path, colmap_directory: Path) -> None:
        raise RuntimeError("conversion failed")

    monkeypatch.setattr(point_cloud_compute, "generate_plan_point_cloud", fail)

    response = client.get(
        f"/buildings/{BUILDING_ID}/reconstructions/{reconstruction_id}/view-params"
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Reconstruction view parameters not found"}


def test_point_cloud_artifacts_are_generated_once_across_requests(
    reconstruction_api: tuple[TestClient, UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, building_id = reconstruction_api
    reconstruction_id, splat_path = _completed_reconstruction_with_splat(
        client,
        building_id,
    )
    _fake_point_cloud_colmap(monkeypatch)
    _create_sparse_model(splat_path)
    calls: list[Path] = []
    original = point_cloud_compute.generate_plan_point_cloud

    def counting_generate(splat_path: Path, colmap_directory: Path) -> None:
        calls.append(splat_path)
        original(splat_path, colmap_directory)

    monkeypatch.setattr(
        point_cloud_compute, "generate_plan_point_cloud", counting_generate
    )
    url = f"/buildings/{BUILDING_ID}/reconstructions/{reconstruction_id}"

    assert client.get(f"{url}/point-cloud").status_code == 200
    assert client.get(f"{url}/view-params").status_code == 200
    assert client.get(f"{url}/point-cloud").status_code == 200

    assert calls == [splat_path]


def test_point_cloud_generation_failure_answers_not_found(
    reconstruction_api: tuple[TestClient, UUID],
) -> None:
    client, building_id = reconstruction_api
    reconstruction_id, splat_path = _completed_reconstruction_with_splat(
        client,
        building_id,
    )
    # No colmap/sparse/0: the real conversion raises before writing anything.
    url = f"/buildings/{BUILDING_ID}/reconstructions/{reconstruction_id}"

    binary_response = client.get(f"{url}/point-cloud")

    assert binary_response.status_code == 404
    assert binary_response.json() == {"detail": "File not found"}
    assert not splat_path.with_name(POINT_CLOUD_BINARY_FILENAME).exists()
    assert not splat_path.with_name(POINT_CLOUD_META_FILENAME).exists()


def test_concurrent_point_cloud_requests_generate_once(
    reconstruction_api: tuple[TestClient, UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, building_id = reconstruction_api
    reconstruction_id, splat_path = _completed_reconstruction_with_splat(
        client,
        building_id,
    )
    _fake_point_cloud_colmap(monkeypatch)
    _create_sparse_model(splat_path)
    started = threading.Event()
    release = threading.Event()
    calls: list[Path] = []
    original = point_cloud_compute.generate_plan_point_cloud

    def blocking_generate(splat_path: Path, colmap_directory: Path) -> None:
        calls.append(splat_path)
        started.set()
        assert release.wait(timeout=30), "generation was never released"
        original(splat_path, colmap_directory)

    monkeypatch.setattr(
        point_cloud_compute, "generate_plan_point_cloud", blocking_generate
    )
    url = f"/buildings/{BUILDING_ID}/reconstructions/{reconstruction_id}"

    with ThreadPoolExecutor(max_workers=2) as pool:
        binary_request = pool.submit(client.get, f"{url}/point-cloud")
        view_request = pool.submit(client.get, f"{url}/view-params")
        assert started.wait(timeout=30), "generation never started"
        assert len(calls) == 1
        release.set()
        binary_response = binary_request.result(timeout=30)
        view_response = view_request.result(timeout=30)

    assert binary_response.status_code == 200
    assert view_response.status_code == 200
    assert (
        binary_response.content
        == splat_path.with_name(POINT_CLOUD_BINARY_FILENAME).read_bytes()
    )
    assert calls == [splat_path]


def test_nested_reconstruction_routes_hide_foreign_building(
    reconstruction_api: tuple[TestClient, UUID],
) -> None:
    client, building_id = reconstruction_api
    created = _submit_reconstruction(client, building_id).json()

    original_override = client.app.dependency_overrides[require_user]
    client.app.dependency_overrides[require_user] = lambda: User(
        id=OTHER_USER_ID,
        keycloak_sub="subject-2",
        terms_accepted_version=config.TERMS_VERSION,
    )
    try:
        assert (
            client.get(f"/buildings/{building_id}/reconstructions").status_code == 404
        )
        assert (
            client.get(
                f"/buildings/{building_id}/reconstructions/{created['id']}"
            ).status_code
            == 404
        )
    finally:
        client.app.dependency_overrides[require_user] = original_override


def test_nested_reconstruction_routes_require_authentication(
    reconstruction_api: tuple[TestClient, UUID],
) -> None:
    client, building_id = reconstruction_api
    original_override = client.app.dependency_overrides.pop(require_user)
    try:
        response = client.get(f"/buildings/{building_id}/reconstructions")
    finally:
        client.app.dependency_overrides[require_user] = original_override

    assert response.status_code == 401


def test_nested_reconstruction_logs_bridge_to_prefect(
    monkeypatch: pytest.MonkeyPatch,
    reconstruction_api: tuple[TestClient, UUID],
) -> None:
    client, building_id = reconstruction_api
    reconstruction_id = _submit_reconstruction(client, building_id).json()["id"]

    async def fake_get_owned(workflow_id: UUID, owner_id: UUID):
        assert workflow_id == WORKFLOW_ID
        assert owner_id == USER_ID
        return SimpleNamespace(id=workflow_id)

    class Item:
        def to_sse_event(self) -> str:
            return 'event: log\ndata: {"message":"started"}\n\n'

    async def fake_stream(flow_run: object):
        yield Item()

    monkeypatch.setattr(reconstruction_views, "get_owned_workflow_run", fake_get_owned)
    monkeypatch.setattr(reconstruction_views, "stream_workflow_logs", fake_stream)

    response = client.get(
        f"/buildings/{building_id}/reconstructions/{reconstruction_id}/logs"
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert '"message":"started"' in response.text


def test_nested_reconstruction_logs_map_prefect_failure_to_503(
    monkeypatch: pytest.MonkeyPatch,
    reconstruction_api: tuple[TestClient, UUID],
) -> None:
    client, building_id = reconstruction_api
    reconstruction_id = _submit_reconstruction(client, building_id).json()["id"]

    async def fail_get_owned(workflow_id: UUID, owner_id: UUID):
        raise OSError("Prefect offline")

    monkeypatch.setattr(reconstruction_views, "get_owned_workflow_run", fail_get_owned)

    response = client.get(
        f"/buildings/{building_id}/reconstructions/{reconstruction_id}/logs"
    )

    assert response.status_code == 503
    assert response.json() == {"detail": "Workflow service is unavailable"}


@pytest.mark.parametrize("use_scitas", [False, True])
def test_nested_reconstruction_cancel_requests_slurm_job_cancellation(
    reconstruction_api: tuple[TestClient, UUID],
    monkeypatch: pytest.MonkeyPatch,
    use_scitas: bool,
) -> None:
    client, building_id = reconstruction_api
    created = _submit_reconstruction(client, building_id).json()
    reconstruction_id = UUID(created["id"])

    async def fake_cancel_workflow(workflow_id: UUID) -> None:
        assert workflow_id == WORKFLOW_ID

    monkeypatch.setattr(workflow_common, "cancel_workflow", fake_cancel_workflow)
    monkeypatch.setattr(config, "USE_SCITAS", use_scitas)
    cancelled_workspaces: list[str] = []
    monkeypatch.setattr(
        scitas_compute,
        "cancel_registered_jobs",
        cancelled_workspaces.append,
    )

    response = client.post(
        f"/buildings/{building_id}/reconstructions/{reconstruction_id}/cancel"
    )

    assert response.status_code == 202
    assert response.json()["status"] == "cancelling"
    if use_scitas:
        assert cancelled_workspaces == [reconstruction_id.hex]
    else:
        assert cancelled_workspaces == []


def test_cancellation_failure_keeps_persisted_status_and_can_be_retried(
    reconstruction_api: tuple[TestClient, UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, building_id = reconstruction_api
    reconstruction_id = _submit_reconstruction(client, building_id).json()["id"]
    url = f"/buildings/{building_id}/reconstructions/{reconstruction_id}"
    cancel = AsyncMock(side_effect=OSError("Prefect unavailable"))
    monkeypatch.setattr(workflow_common, "cancel_workflow", cancel)

    assert client.post(f"{url}/cancel").status_code == 503
    assert client.get(url).json()["status"] == "cancelling"
    cancel.side_effect = None
    retried = client.post(f"{url}/cancel")
    assert retried.status_code == 202
    assert retried.json()["status"] == "cancelling"
    assert cancel.await_count == 2


def test_cancellation_returns_the_state_written_by_an_early_workflow_hook(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run() -> None:
        async with reconstruction_service() as (service, session, engine, building, _):
            row = Reconstruction(
                building_id=building.id,
                settings={},
                status=ReconstructionStatus.RUNNING,
                prefect_workflow_id=WORKFLOW_ID,
            )
            session.add(row)
            await session.commit()

            @asynccontextmanager
            async def hook_service():
                async with AsyncSession(engine, expire_on_commit=False) as hook_session:
                    yield ReconstructionService(hook_session)

            async def cancel_workflow(workflow_id: UUID) -> None:
                await splat_workflow._reconstruction_cancelled_hook(
                    None,
                    SimpleNamespace(
                        id=workflow_id, parameters={"reconstruction_id": str(row.id)}
                    ),
                    SimpleNamespace(message="Cancelled", name="Cancelling"),
                )

            monkeypatch.setattr(splat_workflow, "_reconstruction_service", hook_service)
            monkeypatch.setattr(workflow_common, "cancel_workflow", cancel_workflow)
            monkeypatch.setattr(config, "USE_SCITAS", False)
            result = await service.cancel(row.id)
            assert result.status == ReconstructionStatus.CANCELLED

    asyncio.run(run())


def test_nested_reconstruction_routes_map_database_failures_to_503(
    reconstruction_api: tuple[TestClient, UUID],
) -> None:
    client, building_id = reconstruction_api

    class FailingReconstructionService(ReconstructionService):
        def __init__(self) -> None:
            pass

        async def list(self, **kwargs: object) -> Page[Reconstruction]:
            raise OperationalError("SELECT", {}, RuntimeError("offline"))

    client.app.dependency_overrides[reconstruction_views.get_reconstruction_service] = (
        FailingReconstructionService
    )

    response = client.get(f"/buildings/{building_id}/reconstructions")

    assert response.status_code == 503
    assert response.json() == {"detail": "Reconstruction database is unavailable"}


@pytest.mark.parametrize("use_frame_picker", [False, True])
@pytest.mark.parametrize("use_masks", [False, True])
@pytest.mark.parametrize("use_geometry", [False, True])
def test_reconstruction_flow_records_milestones_and_artifacts(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    use_frame_picker: bool,
    use_masks: bool,
    use_geometry: bool,
) -> None:
    updates: list[tuple[float, ReconstructionArtifactUpdate | None]] = []
    steps: list[str] = []
    reconstruction_id = uuid4()
    settings = SplatGenerationWorkflowSettings(
        frame_picker=FramePickerSettings() if use_frame_picker else None,
        spirula_sfm=SpirulaSfmSettings(
            remove_objects=ObjectMaskSettings(enabled=use_masks, prompts=["person"]),
        ),
        spirula_geometry=SpirulaGeometrySettings(compute_normals=use_geometry),
    )

    class FakeRunLogger:
        def info(self, *args: object) -> None:
            pass

    async def capture_progress(
        received_id: UUID | None,
        *,
        progress: float,
        artifacts: ReconstructionArtifactUpdate | None = None,
        current_step: str | None = None,
    ) -> splat_workflow.ProgressWriteOutcome:
        assert received_id == reconstruction_id
        updates.append((progress, artifacts))
        if current_step is not None:
            steps.append(current_step)
        return "recorded"

    async def fake_extract_frames(**kwargs):
        assert steps[-1] == "extract-video-frames"
        return kwargs["frames_directory"]

    async def fake_pick_frames(**kwargs):
        assert steps[-1] == "pick-video-frames"
        return str(tmp_path / "frames")

    async def fake_masks(**kwargs):
        assert steps[-1] == "generate-masks"

    async def fake_sfm(**kwargs):
        assert steps[-1] == "reconstruct-with-spirula-sfm"
        return str(tmp_path / "colmap")

    async def fake_geometry(**kwargs):
        assert steps[-1] == "predict-geometry-maps"
        return kwargs["dataset_directory"]

    async def fake_train(**kwargs):
        assert steps[-1] == "train-with-spirula"
        return str(tmp_path / "splat.ply")

    async def fake_point_cloud(**kwargs):
        assert steps[-1] == "generate-plan-point-cloud"

    monkeypatch.setattr(splat_workflow, "get_run_logger", lambda: FakeRunLogger())
    monkeypatch.setattr(
        splat_workflow,
        "_record_reconstruction_progress",
        capture_progress,
    )
    monkeypatch.setattr(
        splat_workflow,
        "extract_frames_task",
        fake_extract_frames,
    )
    monkeypatch.setattr(
        splat_workflow,
        "pick_frames_task",
        fake_pick_frames,
    )
    monkeypatch.setattr(
        splat_workflow,
        "reconstruct_with_spirula_task",
        fake_sfm,
    )
    monkeypatch.setattr(splat_workflow, "generate_masks_task", fake_masks)
    monkeypatch.setattr(splat_workflow, "predict_geometry_maps_task", fake_geometry)
    monkeypatch.setattr(
        splat_workflow,
        "train_with_spirula_task",
        fake_train,
    )
    monkeypatch.setattr(
        splat_workflow,
        "generate_plan_point_cloud_task",
        fake_point_cloud,
    )

    result = asyncio.run(
        splat_workflow.splat_generation_flow.fn(
            artifact_id=reconstruction_id,
            workspace_directory=str(tmp_path),
            video_path=str(tmp_path / "input.mp4"),
            raw_frames_directory=str(tmp_path / "raw"),
            frames_directory=str(tmp_path / "frames"),
            colmap_directory=str(tmp_path / "colmap"),
            splat_path=str(tmp_path / "splat.ply"),
            settings=settings,
            owner_id=USER_ID,
            reconstruction_id=reconstruction_id,
        )
    )

    assert result == str(tmp_path / "splat.ply")
    expected_progress = [0.05, 0.25, 0.4]
    expected_steps = ["extract-video-frames"]
    if use_frame_picker:
        expected_steps.append("pick-video-frames")
    if use_masks:
        expected_progress.append(0.5)
        expected_steps.append("generate-masks")
    expected_steps.append("reconstruct-with-spirula-sfm")
    if use_geometry:
        expected_progress.append(0.65)
        expected_steps.append("predict-geometry-maps")
    expected_progress.extend([0.7, 0.92, 0.95])
    expected_steps.extend(["train-with-spirula", "generate-plan-point-cloud"])
    assert [progress for progress, _ in updates] == expected_progress
    assert steps == expected_steps

    first_artifacts = updates[1][1]
    assert first_artifacts is not None
    if use_frame_picker:
        assert first_artifacts.raw_frames_directory == str(tmp_path / "raw")
        assert first_artifacts.frames_directory is None
    else:
        assert first_artifacts.raw_frames_directory is None
        assert first_artifacts.frames_directory == str(tmp_path / "frames")
    assert updates[-1][1] == ReconstructionArtifactUpdate(
        splat_path=str(tmp_path / "splat.ply")
    )


def test_reconstruction_flow_hooks_publish_terminal_states(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, object]] = []
    reconstruction_id = uuid4()
    flow_run = SimpleNamespace(
        id=WORKFLOW_ID,
        parameters={
            "reconstruction_id": str(reconstruction_id),
            "workspace_directory": "/data/workspace",
            "video_path": "/data/input.mp4",
            "raw_frames_directory": "/data/raw",
            "frames_directory": "/data/frames",
            "colmap_directory": "/data/colmap",
            "splat_path": "/data/splat.ply",
            "settings": {"frame_picker": {}},
        },
    )

    class FakeReconstructionService:
        async def mark_running(self, received_id: UUID, **kwargs: object) -> None:
            assert received_id == reconstruction_id
            calls.append(("running", kwargs["prefect_workflow_id"]))

        async def mark_completed(self, received_id: UUID, **kwargs: object) -> None:
            assert received_id == reconstruction_id
            calls.append(("completed", kwargs["artifacts"]))

        async def mark_failed(self, received_id: UUID, **kwargs: object) -> None:
            assert received_id == reconstruction_id
            calls.append(("failed", kwargs["error_message"]))

        async def mark_cancelled(self, received_id: UUID, **kwargs: object) -> None:
            assert received_id == reconstruction_id
            calls.append(("cancelled", kwargs["error_message"]))

        async def mark_crashed(self, received_id: UUID, **kwargs: object) -> None:
            assert received_id == reconstruction_id
            calls.append(("crashed", kwargs["error_message"]))

    @asynccontextmanager
    async def fake_service_context():
        yield FakeReconstructionService()

    monkeypatch.setattr(
        splat_workflow,
        "_reconstruction_service",
        fake_service_context,
    )
    state = SimpleNamespace(message="state message", name="State")

    async def run() -> None:
        await splat_workflow._reconstruction_running_hook(None, flow_run, state)
        await splat_workflow._reconstruction_completed_hook(None, flow_run, state)
        await splat_workflow._reconstruction_failed_hook(None, flow_run, state)
        await splat_workflow._reconstruction_cancelled_hook(None, flow_run, state)
        await splat_workflow._reconstruction_crashed_hook(None, flow_run, state)

    asyncio.run(run())

    assert calls[0] == ("running", WORKFLOW_ID)
    assert calls[1] == (
        "completed",
        ReconstructionArtifactUpdate(
            workspace_directory="/data/workspace",
            input_video_path="/data/input.mp4",
            raw_frames_directory="/data/raw",
            frames_directory="/data/frames",
            colmap_directory="/data/colmap",
            splat_path="/data/splat.ply",
        ),
    )
    assert calls[2:] == [
        ("failed", "state message"),
        ("cancelled", "state message"),
        ("crashed", "state message"),
    ]


def test_building_from_reconstruction_requires_authentication(
    reconstruction_api: tuple[TestClient, UUID],
) -> None:
    client, _ = reconstruction_api
    before = client.get("/buildings").json()["items"]
    original = client.app.dependency_overrides.pop(require_user)
    try:
        assert _submit_building_from_reconstruction(client).status_code == 401
    finally:
        client.app.dependency_overrides[require_user] = original
    assert client.get("/buildings").json()["items"] == before


@pytest.mark.parametrize("failed_model", [Building, Reconstruction])
def test_building_from_reconstruction_handles_database_insert_failure(
    reconstruction_api: tuple[TestClient, UUID],
    failed_model: type[Building] | type[Reconstruction],
    tmp_path: Path,
) -> None:
    from sqlalchemy import event

    client, _ = reconstruction_api
    before = client.get("/buildings").json()["items"]

    def fail_insert(*args: object) -> None:
        raise OperationalError("INSERT", {}, RuntimeError("offline"))

    event.listen(failed_model, "before_insert", fail_insert)
    try:
        response = _submit_building_from_reconstruction(client)
    finally:
        event.remove(failed_model, "before_insert", fail_insert)
    assert response.status_code == 503
    assert response.json() == {"detail": "Building database is unavailable"}
    assert client.get("/buildings").json()["items"] == before
    # The completed upload survives; no reconstruction artifacts were created.
    assert [
        p for p in tmp_path.iterdir() if p.name not in {"tus-uploads", "data"}
    ] == []


def test_delete_removes_files_and_row_for_completed_reconstruction(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(workflow_common, "WORKFLOW_DATA_DIRECTORY", tmp_path)
    cancel_calls: list[UUID] = []

    async def fake_cancel(workflow_id: UUID) -> None:
        cancel_calls.append(workflow_id)

    monkeypatch.setattr(workflow_common, "cancel_workflow", fake_cancel)

    async def run() -> None:
        async with reconstruction_service() as (service, _, _, building, _):
            reconstruction, root = _stored_reconstruction(
                tmp_path,
                building.id,
                status=ReconstructionStatus.COMPLETED,
            )
            service._session.add(reconstruction)
            await service._session.commit()

            await service.delete(reconstruction.id)

            assert not root.exists()
            assert reconstruction.input_video_path is not None
            assert Path(reconstruction.input_video_path).read_bytes() == b"video bytes"
            assert await service.get(reconstruction.id, building_id=building.id) is None
            assert (await service.list(building_id=building.id)).items == []
            assert cancel_calls == []

    asyncio.run(run())


@pytest.mark.parametrize("use_scitas", [False, True])
@pytest.mark.parametrize(
    "status", [ReconstructionStatus.RUNNING, ReconstructionStatus.CANCELLING]
)
def test_delete_cancels_scitas_jobs_for_processing_reconstruction(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    use_scitas: bool,
    status: ReconstructionStatus,
) -> None:
    monkeypatch.setattr(config, "USE_SCITAS", use_scitas)
    monkeypatch.setattr(workflow_common, "WORKFLOW_DATA_DIRECTORY", tmp_path)
    cancel_calls: list[UUID] = []

    async def fake_cancel(workflow_id: UUID) -> None:
        cancel_calls.append(workflow_id)

    monkeypatch.setattr(workflow_common, "cancel_workflow", fake_cancel)
    cancelled_workspaces: list[str] = []
    monkeypatch.setattr(
        scitas_compute,
        "cancel_registered_jobs",
        cancelled_workspaces.append,
    )

    async def run() -> None:
        async with reconstruction_service() as (service, _, _, building, _):
            reconstruction, root = _stored_reconstruction(
                tmp_path,
                building.id,
                status=status,
                workflow_id=WORKFLOW_ID,
            )
            service._session.add(reconstruction)
            await service._session.commit()

            await service.delete(reconstruction.id)

            assert not root.exists()
            assert reconstruction.input_video_path is not None
            assert Path(reconstruction.input_video_path).read_bytes() == b"video bytes"
            assert await service.get(reconstruction.id, building_id=building.id) is None
            if use_scitas:
                assert cancelled_workspaces == [reconstruction.id.hex]
            else:
                assert cancelled_workspaces == []

    asyncio.run(run())


def test_delete_cancels_running_workflow_then_removes_files_and_row(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(workflow_common, "WORKFLOW_DATA_DIRECTORY", tmp_path)
    cancel_calls: list[UUID] = []

    async def fake_cancel(workflow_id: UUID) -> None:
        cancel_calls.append(workflow_id)

    monkeypatch.setattr(workflow_common, "cancel_workflow", fake_cancel)

    async def run() -> None:
        async with reconstruction_service() as (service, _, _, building, _):
            reconstruction, root = _stored_reconstruction(
                tmp_path,
                building.id,
                status=ReconstructionStatus.RUNNING,
                workflow_id=WORKFLOW_ID,
            )
            service._session.add(reconstruction)
            await service._session.commit()

            await service.delete(reconstruction.id)

            assert cancel_calls == [WORKFLOW_ID]
            assert not root.exists()
            assert reconstruction.input_video_path is not None
            assert Path(reconstruction.input_video_path).read_bytes() == b"video bytes"
            assert await service.get(reconstruction.id, building_id=building.id) is None

    asyncio.run(run())


def test_delete_removes_files_and_row_for_failed_reconstruction(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(workflow_common, "WORKFLOW_DATA_DIRECTORY", tmp_path)
    cancel_calls: list[UUID] = []

    async def fake_cancel(workflow_id: UUID) -> None:
        cancel_calls.append(workflow_id)

    monkeypatch.setattr(workflow_common, "cancel_workflow", fake_cancel)

    async def run() -> None:
        async with reconstruction_service() as (service, _, _, building, _):
            reconstruction, root = _stored_reconstruction(
                tmp_path,
                building.id,
                status=ReconstructionStatus.FAILED,
                workflow_id=WORKFLOW_ID,
            )
            service._session.add(reconstruction)
            await service._session.commit()

            await service.delete(reconstruction.id)

            assert cancel_calls == []
            assert not root.exists()
            assert reconstruction.input_video_path is not None
            assert Path(reconstruction.input_video_path).read_bytes() == b"video bytes"
            assert await service.get(reconstruction.id, building_id=building.id) is None

    asyncio.run(run())


def test_delete_tolerates_missing_workflow_run(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(workflow_common, "WORKFLOW_DATA_DIRECTORY", tmp_path)
    cancel_calls: list[UUID] = []

    async def fake_cancel(workflow_id: UUID) -> None:
        cancel_calls.append(workflow_id)
        raise WorkflowNotFoundError

    monkeypatch.setattr(workflow_common, "cancel_workflow", fake_cancel)

    async def run() -> None:
        async with reconstruction_service() as (service, _, _, building, _):
            reconstruction, root = _stored_reconstruction(
                tmp_path,
                building.id,
                status=ReconstructionStatus.SCHEDULED,
                workflow_id=WORKFLOW_ID,
            )
            service._session.add(reconstruction)
            await service._session.commit()

            await service.delete(reconstruction.id)

            assert cancel_calls == [WORKFLOW_ID]
            assert not root.exists()
            assert reconstruction.input_video_path is not None
            assert Path(reconstruction.input_video_path).read_bytes() == b"video bytes"
            assert await service.get(reconstruction.id, building_id=building.id) is None

    asyncio.run(run())


def test_nested_reconstruction_delete_route(
    reconstruction_api: tuple[TestClient, UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, building_id = reconstruction_api
    cancel_calls: list[UUID] = []

    async def fake_cancel(workflow_id: UUID) -> None:
        cancel_calls.append(workflow_id)

    monkeypatch.setattr(workflow_common, "cancel_workflow", fake_cancel)

    response = _submit_reconstruction(client, building_id)
    assert response.status_code == 202
    created = response.json()
    reconstruction_id = UUID(created["id"])
    directory = Path(created["workspace_directory"])
    url = f"/buildings/{building_id}/reconstructions/{reconstruction_id}"
    other_building_id = client.post("/buildings", json={}).json()["id"]

    assert (
        client.delete(
            f"/buildings/{other_building_id}/reconstructions/{reconstruction_id}"
        ).status_code
        == 404
    )
    assert client.get(url).status_code == 200

    assert client.delete(url).status_code == 204
    assert client.delete(url).status_code == 204
    assert cancel_calls == [WORKFLOW_ID]
    assert not directory.exists()
    assert client.get(url).status_code == 404
    assert client.get(f"/buildings/{building_id}/reconstructions").json() == {
        "items": [],
        "total": 0,
    }
    assert client.get("/buildings?reconstruction_status=processing").json() == {
        "items": [],
        "total": 0,
    }
    listed_building = next(
        row
        for row in client.get("/buildings").json()["items"]
        if row["id"] == str(building_id)
    )
    assert listed_building["latest_reconstruction"] is None
    assert (
        client.delete(f"/buildings/{building_id}/reconstructions/{uuid4()}").status_code
        == 404
    )


def test_building_delete_removes_reconstruction_files_and_cancels_workflows(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(workflow_common, "WORKFLOW_DATA_DIRECTORY", tmp_path)
    cancel_calls: list[UUID] = []

    async def fake_cancel(workflow_id: UUID) -> None:
        cancel_calls.append(workflow_id)

    monkeypatch.setattr(workflow_common, "cancel_workflow", fake_cancel)

    async def run() -> None:
        async with reconstruction_service() as (
            service,
            session,
            engine,
            first,
            second,
        ):
            running, running_root = _stored_reconstruction(
                tmp_path,
                first.id,
                status=ReconstructionStatus.RUNNING,
                workflow_id=WORKFLOW_ID,
            )
            completed, completed_root = _stored_reconstruction(
                tmp_path,
                first.id,
                status=ReconstructionStatus.COMPLETED,
            )
            foreign, foreign_root = _stored_reconstruction(
                tmp_path,
                second.id,
                status=ReconstructionStatus.COMPLETED,
            )
            session.add_all([running, completed, foreign])
            await session.commit()

            buildings = BuildingService(session)
            await buildings.delete(first)

            assert cancel_calls == [WORKFLOW_ID]
            assert not running_root.exists()
            assert not completed_root.exists()
            assert foreign_root.exists()
            assert await session.get(Building, BUILDING_ID) is None
            assert await session.get(Building, OTHER_BUILDING_ID) is not None
            assert await session.get(Reconstruction, running.id) is None
            assert await session.get(Reconstruction, completed.id) is None
            assert await session.get(Reconstruction, foreign.id) is not None

    asyncio.run(run())
