import logging
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.core.security import decode_access_token
from app.db.session import get_db
from app.models.user import User
from app.repositories.users import UserRepository
from app.services.token_sessions import get_token_session_store

logger = logging.getLogger(__name__)

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")

DbSession = Annotated[Session, Depends(get_db)]
TokenText = Annotated[str, Depends(oauth2_scheme)]


def get_current_user(db: DbSession, token: TokenText) -> User:
    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = decode_access_token(token)
        user_id = payload.get("sub")
        sid = payload.get("sid")
        if not isinstance(user_id, str) or not isinstance(sid, str):
            raise jwt.InvalidTokenError("Invalid access token")
        if not get_token_session_store().is_session_active(user_id=user_id, sid=sid):
            raise jwt.InvalidTokenError("Inactive session")
    except jwt.PyJWTError as exc:
        logger.warning("access token rejected reason=%s", exc)
        raise credentials_error from exc

    try:
        user_id_int = int(user_id)
    except ValueError as exc:
        logger.warning("access token rejected user_id=%s reason=invalid_subject", user_id)
        raise credentials_error from exc

    user = UserRepository(db).get_by_id(user_id_int)
    if user is None or not user.is_active:
        logger.warning("access token rejected user_id=%s reason=user_inactive_or_missing", user_id)
        raise credentials_error
    logger.debug("access token accepted user_id=%s sid=%s", user_id, sid[:8])
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_current_admin_user(current_user: CurrentUser) -> User:
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not enough permissions",
        )
    return current_user


CurrentAdminUser = Annotated[User, Depends(get_current_admin_user)]
