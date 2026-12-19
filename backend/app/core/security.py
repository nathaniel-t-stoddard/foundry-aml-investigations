"""Bearer-token auth with demo personas and group-based authorization.

Groups map onto Foundry-style group membership that action submission criteria reference.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from app.core.config import Settings, get_settings


class User(BaseModel):
    username: str
    display_name: str
    title: str
    groups: list[str]

    def in_any(self, groups: list[str]) -> bool:
        return bool(set(self.groups) & set(groups))


PERSONAS: dict[str, User] = {
    "analyst": User(
        username="analyst",
        display_name="Avery Chen",
        title="AML Analyst (alert triage)",
        groups=["analyst", "investigator"],
    ),
    "investigator": User(
        username="investigator",
        display_name="Jordan Reyes",
        title="Senior Investigator",
        groups=["analyst", "senior_investigator", "investigator"],
    ),
    "investigator2": User(
        username="investigator2",
        display_name="Sam Okafor",
        title="Senior Investigator",
        groups=["analyst", "senior_investigator", "investigator"],
    ),
    "bsa_officer": User(
        username="bsa_officer", display_name="Morgan Patel", title="BSA Officer", groups=["bsa_officer", "investigator"]
    ),
    "admin": User(
        username="admin",
        display_name="Platform Admin",
        title="Administrator",
        groups=["analyst", "senior_investigator", "bsa_officer", "investigator", "admin"],
    ),
}

_bearer = HTTPBearer(auto_error=False)
ALGORITHM = "HS256"


def issue_token(user: User, settings: Settings) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": user.username,
        "name": user.display_name,
        "groups": user.groups,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.jwt_ttl_minutes)).timestamp()),
        "iss": "aml-investigations",
    }
    return jwt.encode(payload, settings.jwt_secret.get_secret_value(), algorithm=ALGORITHM)


def decode_token(token: str, settings: Settings) -> User:
    try:
        claims = jwt.decode(
            token, settings.jwt_secret.get_secret_value(), algorithms=[ALGORITHM], issuer="aml-investigations"
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token") from exc
    persona = PERSONAS.get(str(claims.get("sub")))
    if persona is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Unknown principal")
    return persona


async def current_user(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> User:
    if creds is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "Missing bearer token", headers={"WWW-Authenticate": "Bearer"}
        )
    return decode_token(creds.credentials, settings)


CurrentUser = Annotated[User, Depends(current_user)]
