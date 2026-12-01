from typing import Annotated

import requests
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from api.config import config
from api.models.user import User
from api.services.auth import require_user
from api.services.powersync import PowerSyncSigner, get_powersync_signer

router = APIRouter()


class TokenRequest(BaseModel):
    """Authorization code returned by the Keycloak login page."""

    code: str
    redirect_uri: str


class TokenResponse(BaseModel):
    """Access token issued by Keycloak after a successful exchange."""

    access_token: str
    token_type: str
    expires_in: int


class PowerSyncTokenResponse(BaseModel):
    token: str


def _token_url() -> str:
    return f"{config.KEYCLOAK_ENDPOINT}/realms/{config.KEYCLOAK_REALM}/protocol/openid-connect/token"


def _redirect_uri() -> str:
    """Redirect URI expected from the frontend, derived from APP_URL.

    This must match the frontend construction in src/boot/api.ts:
    `${window.location.origin}${window.location.pathname}#/callback`.
    """

    return f"{config.APP_URL.rstrip('/')}/#/callback"


@router.post("/token", response_model=TokenResponse)
def exchange_code(req: TokenRequest) -> TokenResponse:
    """Exchange the authorization code for an access token.

    The exchange is performed server-side so that the client secret never
    reaches the browser. Returns the access token to be stored by the client.

    Defined as a plain (sync) function so FastAPI runs it in a worker
    threadpool. The requests.post call against Keycloak is blocking and must
    not run on the event loop.
    """

    expected_redirect_uri = _redirect_uri()
    if req.redirect_uri != expected_redirect_uri:
        raise HTTPException(
            status_code=400,
            detail="Redirect URI does not match the expected value",
        )

    data = {
        "grant_type": "authorization_code",
        "client_id": config.KEYCLOAK_CLIENT_ID,
        "client_secret": config.KEYCLOAK_CLIENT_SECRET,
        "code": req.code,
        "redirect_uri": req.redirect_uri,
    }

    try:
        response = requests.post(_token_url(), data=data, timeout=15)
        response.raise_for_status()
        payload = response.json()
    except requests.RequestException as exc:
        raise HTTPException(
            status_code=400,
            detail="Token exchange with Keycloak failed",
        ) from exc
    except ValueError as exc:
        # response.raise_for_status() or response.json() raised on a non-JSON
        # or unsuccessful body.
        raise HTTPException(
            status_code=400,
            detail="Unexpected response from Keycloak during token exchange",
        ) from exc

    access_token = payload.get("access_token")
    if not access_token:
        raise HTTPException(
            status_code=400,
            detail="Keycloak did not return an access token",
        )

    return TokenResponse(
        access_token=access_token,
        token_type=payload.get("token_type", "bearer"),
        expires_in=int(payload.get("expires_in", 0)),
    )


@router.post("/powersync/token")
def issue_powersync_token(
    response: Response,
    current_user: Annotated[User, Depends(require_user)],
    signer: Annotated[PowerSyncSigner, Depends(get_powersync_signer)],
) -> PowerSyncTokenResponse:
    response.headers["Cache-Control"] = "no-store"
    return PowerSyncTokenResponse(
        token=signer.issue(
            user_id=current_user.id,
            issuer=config.APP_URL.rstrip("/"),
        ),
    )


@router.get("/powersync/jwks")
def get_powersync_jwks(
    signer: Annotated[PowerSyncSigner, Depends(get_powersync_signer)],
) -> dict[str, list[dict[str, str]]]:
    return {"keys": [signer.public_jwk()]}
