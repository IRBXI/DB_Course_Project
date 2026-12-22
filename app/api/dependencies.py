from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.container import Services, build_services
from app.models.access import Actor
from app.models.errors import Unauthenticated

bearer = HTTPBearer(auto_error=False)
CredentialsDep = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=1_000_000)]


async def get_services(request: Request) -> AsyncIterator[Services]:
    async with request.app.state.pool.connection() as connection:
        yield build_services(
            connection,
            request.app.state.settings,
            request.app.state.hasher,
        )


ServicesDep = Annotated[Services, Depends(get_services, scope="function")]


def require_token(credentials: CredentialsDep) -> str:
    if credentials is None or not credentials.credentials:
        raise Unauthenticated("A Bearer session token is required.")
    return credentials.credentials


TokenDep = Annotated[str, Depends(require_token)]


async def current_actor(token: TokenDep, services: ServicesDep) -> Actor:
    return await services.authentication.authenticate(token)


async def optional_actor(
    credentials: CredentialsDep, services: ServicesDep
) -> Actor | None:
    if credentials is None:
        return None
    return await services.authentication.authenticate(credentials.credentials)


ActorDep = Annotated[Actor, Depends(current_actor)]
OptionalActorDep = Annotated[Actor | None, Depends(optional_actor)]
