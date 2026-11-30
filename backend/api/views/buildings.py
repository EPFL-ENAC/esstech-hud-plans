from __future__ import annotations

import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel.ext.asyncio.session import AsyncSession

from api.db import get_session
from api.models.building import (
    Building,
    BuildingCreate,
    BuildingFromReconstructionError,
    BuildingFromReconstructionRead,
    BuildingListItemRead,
    BuildingLocationRead,
    BuildingRead,
    BuildingUpdate,
    InvalidBuildingCoordinatesError,
)
from api.models.pagination import Page
from api.models.reconstruction import ReconstructionRead
from api.models.user import User
from api.services.auth import require_user
from api.services.buildings import (
    BuildingDeletedError,
    BuildingNotFoundError,
    BuildingService,
    ReconstructionStatusFilter,
    SortOrder,
)
from api.services.idempotency import IdempotencyInProgressError, IdempotencyService
from api.services.reconstructions import (
    ReconstructionConflictError,
    ReconstructionCreationError,
    ReconstructionInputNotFoundError,
    ReconstructionNotFoundError,
    ReconstructionService,
)
from api.services.uploads import UserUploadsService
from api.views.reconstruction_submission import (
    BuildingFromUploadReconstructionSubmission,
    get_idempotency_service,
    get_reconstruction_service,
    validate_user_upload,
)
from api.views.uploads import get_uploads_service

logger = logging.getLogger(__name__)

router = APIRouter()


def get_building_service(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BuildingService:
    """Build a request-scoped building service."""

    return BuildingService(session)


def _database_unavailable(exc: Exception) -> HTTPException:
    logger.exception("Building database operation failed", exc_info=exc)
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Building database is unavailable",
    )


async def get_current_building(
    building_id: UUID,
    current_user: Annotated[User, Depends(require_user)],
    buildings: Annotated[BuildingService, Depends(get_building_service)],
) -> Building:
    """Load a building owned by the current user without leaking other rows."""

    try:
        building = await buildings.get(building_id, user_id=current_user.id)
    except (OSError, SQLAlchemyError) as exc:
        raise _database_unavailable(exc) from exc

    if building is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Building not found",
        )
    return building


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=BuildingRead,
)
async def create_building(
    payload: BuildingCreate,
    current_user: Annotated[User, Depends(require_user)],
    buildings: Annotated[BuildingService, Depends(get_building_service)],
) -> Building:
    try:
        return await buildings.create(user_id=current_user.id, payload=payload)
    except (OSError, SQLAlchemyError) as exc:
        raise _database_unavailable(exc) from exc


@router.post(
    "/from-reconstruction/from-upload",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=BuildingFromReconstructionRead,
    responses={
        204: {"description": "This operation was already accepted."},
        401: {"description": "Authentication is required."},
        404: {"description": "The upload is unknown or belongs to another user."},
        409: {
            "description": "The operation is being accepted or the upload has failed."
        },
        422: {"description": "Invalid upload ID, building, or workflow settings."},
        503: {"model": BuildingFromReconstructionError},
    },
)
async def create_building_from_reconstruction_upload(
    payload: BuildingFromUploadReconstructionSubmission,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1)],
    current_user: Annotated[User, Depends(require_user)],
    idempotency: Annotated[IdempotencyService, Depends(get_idempotency_service)],
    buildings: Annotated[BuildingService, Depends(get_building_service)],
    reconstructions: Annotated[
        ReconstructionService,
        Depends(get_reconstruction_service),
    ],
    uploads: Annotated[UserUploadsService, Depends(get_uploads_service)],
) -> BuildingFromReconstructionRead | Response:
    """Create a building and reconstruction from a pending or completed upload."""

    try:
        async with idempotency.operation(
            owner_id=current_user.id,
            idempotency_key=idempotency_key,
        ) as should_run:
            if not should_run:
                return Response(status_code=status.HTTP_204_NO_CONTENT)
            upload = await validate_user_upload(
                payload.upload_id,
                user_id=current_user.id,
                uploads=uploads,
            )
            created_building = await buildings.add(
                user_id=current_user.id,
                payload=payload.building,
            )
            reconstruction = await reconstructions.add_from_upload(
                user_id=current_user.id,
                building_id=created_building.id,
                upload_id=upload.id,
                settings=payload.settings,
            )
    except IdempotencyInProgressError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "idempotency_in_progress"},
            headers={"Retry-After": "1"},
        ) from exc
    except ReconstructionInputNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ReconstructionConflictError as exc:
        raise HTTPException(409, str(exc)) from exc
    except (OSError, SQLAlchemyError) as exc:
        raise _database_unavailable(exc) from exc

    building_read = BuildingRead.model_validate(created_building)
    try:
        reconstruction = await reconstructions.schedule_if_ready(reconstruction.id)
    except ReconstructionNotFoundError as exc:
        raise HTTPException(404, "Reconstruction not found") from exc
    except ReconstructionCreationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "message": str(exc),
                "building_id": str(building_read.id),
                "reconstruction_id": str(exc.reconstruction.id),
            },
        ) from exc
    except (OSError, SQLAlchemyError) as exc:
        logger.exception("Reconstruction database operation failed", exc_info=exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "message": "Reconstruction database is unavailable",
                "building_id": str(building_read.id),
            },
        ) from exc

    return BuildingFromReconstructionRead(
        building=building_read,
        reconstruction=ReconstructionRead.model_validate(reconstruction),
    )


@router.get("", response_model=Page[BuildingListItemRead])
async def list_buildings(
    current_user: Annotated[User, Depends(require_user)],
    buildings: Annotated[BuildingService, Depends(get_building_service)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    sort_order: SortOrder = "desc",
    reconstruction_status: Annotated[
        ReconstructionStatusFilter | None,
        Query(
            description="Filter by whether any attempt is waiting for upload, preparing, scheduled, running, or cancelling."
        ),
    ] = None,
    search: Annotated[
        str | None,
        Query(
            description="Case-insensitive substring of the building name; blank means all names."
        ),
    ] = None,
) -> Page[BuildingListItemRead]:
    try:
        return await buildings.list(
            user_id=current_user.id,
            offset=offset,
            limit=limit,
            sort_order=sort_order,
            reconstruction_status=reconstruction_status,
            search=search,
        )
    except (OSError, SQLAlchemyError) as exc:
        raise _database_unavailable(exc) from exc


@router.get("/locations", response_model=list[BuildingLocationRead])
async def list_building_locations(
    current_user: Annotated[User, Depends(require_user)],
    buildings: Annotated[BuildingService, Depends(get_building_service)],
) -> list[BuildingLocationRead]:
    try:
        return await buildings.list_locations(user_id=current_user.id)
    except (OSError, SQLAlchemyError) as exc:
        raise _database_unavailable(exc) from exc


@router.get("/{building_id}", response_model=BuildingRead)
async def get_building(
    building: Annotated[Building, Depends(get_current_building)],
) -> Building:
    return building


@router.put(
    "/{building_id}",
    response_model=BuildingRead,
    responses={
        404: {"description": "Building not found"},
        409: {"description": "Building has been deleted"},
    },
)
async def upsert_building(
    building_id: UUID,
    payload: BuildingCreate,
    current_user: Annotated[User, Depends(require_user)],
    buildings: Annotated[BuildingService, Depends(get_building_service)],
) -> Building:
    try:
        return await buildings.upsert(
            building_id,
            user_id=current_user.id,
            payload=payload,
        )
    except BuildingNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except BuildingDeletedError as exc:
        raise HTTPException(409, str(exc)) from exc
    except (OSError, SQLAlchemyError) as exc:
        raise _database_unavailable(exc) from exc


@router.patch("/{building_id}", response_model=BuildingRead)
async def update_building(
    payload: BuildingUpdate,
    building: Annotated[Building, Depends(get_current_building)],
    buildings: Annotated[BuildingService, Depends(get_building_service)],
) -> Building:
    try:
        return await buildings.update(building, payload)
    except BuildingNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except InvalidBuildingCoordinatesError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (OSError, SQLAlchemyError) as exc:
        raise _database_unavailable(exc) from exc


@router.delete("/{building_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_building(
    building_id: UUID,
    current_user: Annotated[User, Depends(require_user)],
    buildings: Annotated[BuildingService, Depends(get_building_service)],
) -> None:
    try:
        await buildings.soft_delete(building_id, user_id=current_user.id)
    except BuildingNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except (OSError, SQLAlchemyError) as exc:
        raise _database_unavailable(exc) from exc
