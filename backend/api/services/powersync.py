from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from typing import Self
from uuid import UUID

import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    PublicFormat,
    load_pem_private_key,
)
from jwt.algorithms import RSAAlgorithm
from pydantic_settings import BaseSettings


class PowerSyncSettings(BaseSettings):
    POWERSYNC_SIGNING_KEY_FILE: Path


@dataclass(frozen=True)
class PowerSyncSigner:
    private_key: RSAPrivateKey
    kid: str

    @classmethod
    def from_pem(cls, pem: bytes) -> Self:
        private_key = load_pem_private_key(pem, password=None)
        if not isinstance(private_key, RSAPrivateKey) or private_key.key_size < 2048:
            raise ValueError(
                "PowerSync requires an RSA private key of at least 2048 bits"
            )

        public_key_der = private_key.public_key().public_bytes(
            Encoding.DER,
            PublicFormat.SubjectPublicKeyInfo,
        )
        return cls(private_key=private_key, kid=sha256(public_key_der).hexdigest())

    def public_jwk(self) -> dict[str, str]:
        public_jwk = RSAAlgorithm.to_jwk(self.private_key.public_key(), as_dict=True)
        return {
            "kty": "RSA",
            "n": public_jwk["n"],
            "e": public_jwk["e"],
            "kid": self.kid,
            "alg": "RS256",
            "use": "sig",
        }

    def issue(self, *, user_id: UUID, issuer: str) -> str:
        now = datetime.now(UTC)
        return jwt.encode(
            {
                "iss": issuer,
                "aud": "powersync",
                "sub": str(user_id),
                "iat": now,
                "exp": now + timedelta(minutes=5),
            },
            self.private_key,
            algorithm="RS256",
            headers={"kid": self.kid},
        )


@lru_cache
def get_powersync_signer() -> PowerSyncSigner:
    path = PowerSyncSettings().POWERSYNC_SIGNING_KEY_FILE
    return PowerSyncSigner.from_pem(path.read_bytes())
