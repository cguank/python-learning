from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import func, or_, select

from app.api.deps import CurrentUser, DbSession, get_task_for_user
from app.models.attachment import Attachment
from app.models.task import Task
from app.schemas.task import AttachmentRead, TaskCreate, TaskList, TaskRead, TaskStatus, TaskUpdate
from app.services.storage import delete_file, save_upload_file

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
    conditions = []
    if not current_user.is_admin:
        conditions.append(Task.owner_id == current_user.id)
    if status_filter:
        conditions.append(Task.status == status_filter.value)
    if q:
        like = f"%{q}%"
        conditions.append(or_(Task.title.ilike(like), Task.description.ilike(like)))

    total = db.scalar(select(func.count()).select_from(Task).where(*conditions)) or 0
    tasks = db.scalars(
        select(Task)
        .where(*conditions)
        .order_by(Task.updated_at.desc(), Task.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    ).all()

    return TaskList(items=list(tasks), total=total, page=page, size=size)


@router.post("", response_model=TaskRead, status_code=status.HTTP_201_CREATED)
def create_task(task_in: TaskCreate, db: DbSession, current_user: CurrentUser) -> Task:
    task = Task(
        title=task_in.title,
        description=task_in.description,
        status=task_in.status.value,
        priority=task_in.priority,
        due_date=task_in.due_date,
        owner_id=current_user.id,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


@router.get("/{task_id}", response_model=TaskRead)
def read_task(task_id: int, db: DbSession, current_user: CurrentUser) -> Task:
    return get_task_for_user(db, task_id, current_user)


@router.patch("/{task_id}", response_model=TaskRead)
def update_task(
    task_id: int,
    task_in: TaskUpdate,
    db: DbSession,
    current_user: CurrentUser,
) -> Task:
    task = get_task_for_user(db, task_id, current_user)
    updates = task_in.model_dump(exclude_unset=True)
    if "status" in updates and updates["status"] is not None:
        updates["status"] = updates["status"].value

    for field, value in updates.items():
        setattr(task, field, value)

    db.add(task)
    db.commit()
    db.refresh(task)
    return task


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_task(task_id: int, db: DbSession, current_user: CurrentUser) -> None:
    task = get_task_for_user(db, task_id, current_user)
    for attachment in task.attachments:
        delete_file(attachment.path)
    db.delete(task)
    db.commit()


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
    task = get_task_for_user(db, task_id, current_user)
    saved = await save_upload_file(file, task_id=task.id)

    attachment = Attachment(
        filename=saved.filename,
        stored_name=saved.stored_name,
        content_type=saved.content_type,
        size=saved.size,
        path=str(saved.path),
        task_id=task.id,
        uploader_id=current_user.id,
    )
    db.add(attachment)
    db.commit()
    db.refresh(attachment)
    return attachment


@router.get("/{task_id}/attachments", response_model=list[AttachmentRead])
def list_attachments(task_id: int, db: DbSession, current_user: CurrentUser) -> list[Attachment]:
    task = get_task_for_user(db, task_id, current_user)
    return list(task.attachments)


@router.get("/{task_id}/attachments/{attachment_id}/download")
def download_attachment(
    task_id: int,
    attachment_id: int,
    db: DbSession,
    current_user: CurrentUser,
) -> FileResponse:
    get_task_for_user(db, task_id, current_user)
    attachment = db.get(Attachment, attachment_id)
    if attachment is None or attachment.task_id != task_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Attachment not found",
        )

    file_path = Path(attachment.path)
    if not file_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Attachment file missing",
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
    get_task_for_user(db, task_id, current_user)
    attachment = db.get(Attachment, attachment_id)
    if attachment is None or attachment.task_id != task_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Attachment not found",
        )

    delete_file(attachment.path)
    db.delete(attachment)
    db.commit()

