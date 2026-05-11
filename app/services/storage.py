from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException, UploadFile, status

from app.core.config import settings


@dataclass(frozen=True)
class SavedUpload:
    filename: str
    stored_name: str
    content_type: str | None
    size: int
    path: Path


async def save_upload_file(file: UploadFile, task_id: int) -> SavedUpload:
    original_name = Path(file.filename or "upload.bin").name
    suffix = Path(original_name).suffix[:16]
    stored_name = f"{uuid4().hex}{suffix}"
    task_dir = Path(settings.upload_dir) / str(task_id)
    task_dir.mkdir(parents=True, exist_ok=True)
    destination = task_dir / stored_name

    total_size = 0
    try:
        with destination.open("wb") as output:
            while chunk := await file.read(1024 * 1024):
                total_size += len(chunk)
                if total_size > settings.max_upload_size:
                    raise HTTPException(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        detail="Uploaded file is too large",
                    )
                output.write(chunk)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    finally:
        await file.close()

    return SavedUpload(
        filename=original_name,
        stored_name=stored_name,
        content_type=file.content_type,
        size=total_size,
        path=destination,
    )


def delete_file(path: str | Path) -> None:
    Path(path).unlink(missing_ok=True)

