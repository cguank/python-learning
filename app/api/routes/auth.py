from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Response, status
from fastapi.security import OAuth2PasswordRequestForm

from app.api.deps import CurrentAdminUser, CurrentUser, DbSession
from app.core.config import settings
from app.models.user import User
from app.schemas.auth import Token
from app.schemas.user import UserCreate, UserRead
from app.services.auth import AuthService
from app.services.exceptions import AuthenticationError

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)
def register(user_in: UserCreate, db: DbSession) -> User:
    return AuthService(db).register(user_in)


@router.post("/login", response_model=Token)
def login(
    db: DbSession,
    response: Response,
    form_data: OAuth2PasswordRequestForm = Depends(),
) -> Token:
    set_token_response_headers(response)
    token_pair = AuthService(db).login(
        email=form_data.username,
        password=form_data.password,
    )
    set_refresh_token_cookie(response, token_pair.refresh_token)
    return Token(access_token=token_pair.access_token)

# refresh token没有验证redis
@router.post("/refresh", response_model=Token)
def refresh_token(
    db: DbSession,
    response: Response,
    refresh_token_cookie: Annotated[
        str | None,
        Cookie(alias=settings.refresh_token_cookie_name),
    ] = None,
) -> Token:
    if refresh_token_cookie is None:
        raise AuthenticationError()

    set_token_response_headers(response)
    token_pair = AuthService(db).refresh(refresh_token=refresh_token_cookie)
    set_refresh_token_cookie(response, token_pair.refresh_token)
    return Token(access_token=token_pair.access_token)


@router.get("/me", response_model=UserRead)
def read_me(current_user: CurrentUser) -> User:
    return current_user


@router.post("/users/{user_id}/kick", status_code=status.HTTP_204_NO_CONTENT)
def kick_user(user_id: int, _current_admin: CurrentAdminUser, db: DbSession) -> None:
    AuthService(db).kick_user(user_id=user_id)


def set_token_response_headers(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"


def set_refresh_token_cookie(response: Response, refresh_token: str) -> None:
    response.set_cookie(
        key=settings.refresh_token_cookie_name,
        value=refresh_token,
        max_age=settings.refresh_token_expire_days * 24 * 60 * 60,
        httponly=True,
        secure=settings.refresh_token_cookie_secure,
        samesite=settings.refresh_token_cookie_samesite,
        path="/auth/refresh",
    )
