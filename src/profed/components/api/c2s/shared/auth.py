# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Annotated, NoReturn, Optional

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from profed.components.api.c2s.oauth import projection
from profed.components.api.c2s.shared.organizations.acting import acting


def bearer() -> HTTPBearer:
    return HTTPBearer()


def optional_bearer() -> HTTPBearer:
    return HTTPBearer(auto_error=False)


def person_claims(username: str) -> dict:
    return {"preferred_username": username, "sub": username}


def carried(token: dict) -> bool:
    return token.get("via") is None or projection.get_token(token["via"]) is not None


async def organization_claims(token: dict) -> Optional[dict]:
    def claimed(row: Optional[dict]) -> Optional[dict]:
        return (None
                if row is None else
                {**person_claims(row["handle"]), "person": token["username"], "organization": row["id"]})

    return claimed(await acting(token["username"], token["organization"]) if carried(token) else None)


async def claims_of(token: Optional[dict]) -> Optional[dict]:
    return (None if token is None else
            await organization_claims(token) if token.get("organization") else
            person_claims(token["username"]))


async def claims_for(credentials: HTTPAuthorizationCredentials) -> Optional[dict]:
    return await claims_of(projection.get_token(credentials.credentials))


def refused() -> NoReturn:
    raise HTTPException(status_code=401, detail="invalid_token")


async def current_user(credentials: Annotated[HTTPAuthorizationCredentials, Depends(bearer())]) -> dict:
    claims = await claims_for(credentials)
    return claims if claims is not None else refused()


async def current_user_optional(credentials: Annotated[HTTPAuthorizationCredentials | None,
                                                       Depends(optional_bearer())] = None) -> Optional[dict]:
    return None if credentials is None else await claims_for(credentials)


async def current_token(credentials: Annotated[HTTPAuthorizationCredentials, Depends(bearer())]) -> dict:
    token = projection.get_token(credentials.credentials)
    return token if token is not None else refused()


def person_of(claims: dict) -> str:
    return claims.get("person") or claims["preferred_username"]

