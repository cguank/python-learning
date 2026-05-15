from fastapi import APIRouter, File, Query, UploadFile, status
from fastapi.responses import FileResponse

from app.api.deps import CurrentUser, DbSession
from app.models.attachment import Attachment
from app.models.task import Task
from app.schemas.task import AttachmentRead, TaskCreate, TaskList, TaskRead, TaskStatus, TaskUpdate
from app.services.tasks import TaskService

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.get("", response_model=TaskList)
def list_tasks(
    db: DbSession,
    current_user: CurrentUser,
    q: str | None = Query(default=None, max_length=100),
    status_filter: TaskStatus | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
) -> TaskList:
    return TaskService(db).list_tasks(
        current_user=current_user,
        q=q,
        status_filter=status_filter,
        page=page,
        size=size,
    )


@router.post("", response_model=TaskRead, status_code=status.HTTP_201_CREATED)
def create_task(task_in: TaskCreate, db: DbSession, current_user: CurrentUser) -> Task:
    return TaskService(db).create_task(task_in=task_in, current_user=current_user)


@router.get("/{task_id}", response_model=TaskRead)
def read_task(task_id: int, db: DbSession, current_user: CurrentUser) -> Task:
    return TaskService(db).get_task(task_id=task_id, current_user=current_user)


@router.patch("/{task_id}", response_model=TaskRead)
def update_task(
    task_id: int,
    task_in: TaskUpdate,
    db: DbSession,
    current_user: CurrentUser,
) -> Task:
    return TaskService(db).update_task(
        task_id=task_id,
        task_in=task_in,
        current_user=current_user,
    )


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_task(task_id: int, db: DbSession, current_user: CurrentUser) -> None:
    TaskService(db).delete_task(task_id=task_id, current_user=current_user)


@router.post(
    "/{task_id}/attachments",
    response_model=AttachmentRead,
    status_code=status.HTTP_201_CREATED,
)
async def upload_attachment(
    task_id: int,
    db: DbSession,
    current_user: CurrentUser,
    file: UploadFile = File(...),
) -> Attachment:
    return await TaskService(db).upload_attachment(
        task_id=task_id,
        current_user=current_user,
        file=file,
    )


@router.get("/{task_id}/attachments", response_model=list[AttachmentRead])
def list_attachments(task_id: int, db: DbSession, current_user: CurrentUser) -> list[Attachment]:
    return TaskService(db).list_attachments(task_id=task_id, current_user=current_user)


@router.get("/{task_id}/attachments/{attachment_id}/download")
def download_attachment(
    task_id: int,
    attachment_id: int,
    db: DbSession,
    current_user: CurrentUser,
) -> FileResponse:
    attachment, file_path = TaskService(db).get_attachment_download(
        task_id=task_id,
        attachment_id=attachment_id,
        current_user=current_user,
    )

    return FileResponse(
        path=file_path,
        media_type=attachment.content_type,
        filename=attachment.filename,
    )


@router.delete("/{task_id}/attachments/{attachment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_attachment(
    task_id: int,
    attachment_id: int,
    db: DbSession,
    current_user: CurrentUser,
) -> None:
    TaskService(db).delete_attachment(
        task_id=task_id,
        attachment_id=attachment_id,
        current_user=current_user,
    )
