import jwt
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_refresh_token,
    generate_token_id,
    hash_password,
    verify_password,
)
from app.models.user import User
from app.repositories.users import UserRepository
from app.schemas.auth import TokenPair
from app.schemas.user import UserCreate
from app.services.exceptions import AuthenticationError, ConflictError, NotFoundError
from app.services.token_sessions import (
    RefreshTokenInvalidError,
    RefreshTokenReplayError,
    get_token_session_store,
)


class AuthService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.users = UserRepository(db)
        self.token_sessions = get_token_session_store()

    def register(self, user_in: UserCreate) -> User:
        email = user_in.email.lower()
        if self.users.get_by_email(email):
            raise ConflictError("Email already registered")

        user = self.users.create(
            email=email,
            hashed_password=hash_password(user_in.password),
        )
        self.db.commit()
        self.db.refresh(user)
        return user

    def login(self, *, email: str, password: str) -> TokenPair:
        user = self.users.get_by_email(email)
        if user is None or not verify_password(password, user.hashed_password):
            raise AuthenticationError("Incorrect email or password")

        return self._create_token_pair(user)

    def refresh(self, *, refresh_token: str) -> TokenPair:
        try:
            payload = decode_refresh_token(refresh_token)
            user_id = payload.get("sub")
            sid = payload.get("sid")
            old_jti = payload.get("jti")
            if (
                not isinstance(user_id, str)
                or not isinstance(sid, str)
                or not isinstance(old_jti, str)
            ):
                raise AuthenticationError()
            user = self.users.get_by_id(int(user_id))
            if user is None or not user.is_active:
                raise AuthenticationError()

            new_jti = generate_token_id()
            self.token_sessions.rotate_refresh_token(
                user_id=user_id,
                sid=sid,
                old_jti=old_jti,
                new_jti=new_jti,
                ttl_seconds=self._refresh_token_ttl_seconds(),
            )
        except (
            jwt.PyJWTError,
            TypeError,
            ValueError,
            RefreshTokenInvalidError,
            RefreshTokenReplayError,
        ) as exc:
            raise AuthenticationError() from exc

        return TokenPair(
            access_token=create_access_token(subject=user_id, sid=sid),
            refresh_token=create_refresh_token(subject=user_id, sid=sid, jti=new_jti),
        )

    def kick_user(self, *, user_id: int) -> None:
        user = self.users.get_by_id(user_id)
        if user is None:
            raise NotFoundError("User not found")
        self.token_sessions.revoke_user_session(user_id=str(user_id))

    def _create_token_pair(self, user: User) -> TokenPair:
        subject = str(user.id)
        sid = generate_token_id()
        refresh_jti = generate_token_id()
        self.token_sessions.start_session(
            user_id=subject,
            sid=sid,
            refresh_jti=refresh_jti,
            ttl_seconds=self._refresh_token_ttl_seconds(),
        )
        return TokenPair(
            access_token=create_access_token(subject=subject, sid=sid),
            refresh_token=create_refresh_token(
                subject=subject,
                sid=sid,
                jti=refresh_jti,
            ),
        )

    @staticmethod
    def _refresh_token_ttl_seconds() -> int:
        return settings.refresh_token_expire_days * 24 * 60 * 60
