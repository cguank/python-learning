from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password, verify_password
from app.models.user import User
from app.repositories.users import UserRepository
from app.schemas.auth import Token
from app.schemas.user import UserCreate
from app.services.exceptions import AuthenticationError, ConflictError


class AuthService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.users = UserRepository(db)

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

    def login(self, *, email: str, password: str) -> Token:
        user = self.users.get_by_email(email)
        if user is None or not verify_password(password, user.hashed_password):
            raise AuthenticationError("Incorrect email or password")

        return Token(access_token=create_access_token(subject=str(user.id)))

