from fastapi import APIRouter, Response

from app.api.dependencies import ActorDep, ServicesDep, TokenDep
from app.api.schemas import AccountInput, LoginInput, PersonPatch, SessionOutput
from app.models.access import Actor, PersonProfile

router = APIRouter(prefix="/auth", tags=["access"])


@router.post("/register", status_code=201)
async def register(data: AccountInput, services: ServicesDep) -> Actor:
    """Create an attendee account. Use /auth/login to obtain a session token."""
    return await services.authentication.register(data.email, data.display_name, data.password)


@router.post("/login")
async def login(data: LoginInput, services: ServicesDep, response: Response) -> SessionOutput:
    token, expires_at = await services.authentication.login(data.email, data.password)
    response.headers["Cache-Control"] = "no-store"
    return SessionOutput(access_token=token, expires_at=expires_at)


@router.get("/me")
async def me(actor: ActorDep) -> Actor:
    return actor


@router.post("/logout", status_code=204)
async def logout(token: TokenDep, actor: ActorDep, services: ServicesDep) -> None:
    await services.authentication.logout(token)


@router.get("/profile")
async def profile(actor: ActorDep, services: ServicesDep) -> PersonProfile:
    return await services.authorization.profile(actor)


@router.patch("/profile")
async def edit_profile(data: PersonPatch, actor: ActorDep, services: ServicesDep) -> PersonProfile:
    return await services.authorization.edit_profile(actor, data.model_dump(exclude_unset=True))
