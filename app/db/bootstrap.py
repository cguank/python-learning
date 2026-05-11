from sqlalchemy import select

from app.core.config import settings
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.user import User


def bootstrap_first_admin() -> None:
    if not settings.first_admin_email or not settings.first_admin_password:
        return

    with SessionLocal() as db:
        admin = db.scalar(select(User).where(User.email == settings.first_admin_email.lower()))
        if admin is not None:
            return

        db.add(
            User(
                email=settings.first_admin_email.lower(),
                hashed_password=hash_password(settings.first_admin_password),
                is_admin=True,
            )
        )
        db.commit()
