from pathlib import Path

from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.models.attachment import Attachment
from app.models.task import Task
from app.models.user import User
from app.repositories.attachments import AttachmentRepository
from app.repositories.tasks import TaskListQuery, TaskRepository
from app.schemas.task import TaskCreate, TaskList, TaskStatus, TaskUpdate
from app.services.exceptions import NotFoundError
from app.services.storage import delete_file, save_upload_file


class TaskService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.tasks = TaskRepository(db)
        self.attachments = AttachmentRepository(db)

    def list_tasks(
        self,
        *,
        current_user: User,
        q: str | None,
        status_filter: TaskStatus | None,
        page: int,
        size: int,
    ) -> TaskList:
        query = TaskListQuery(
            owner_id=None if current_user.is_admin else current_user.id,
            status=status_filter.value if status_filter else None,
            q=q,
            page=page,
            size=size,
        )
        total = self.tasks.count(query)
        items = self.tasks.list_tasks(query)
        return TaskList(items=items, total=total, page=page, size=size)

    def create_task(self, *, task_in: TaskCreate, current_user: User) -> Task:
        task = self.tasks.create(
            title=task_in.title,
            description=task_in.description,
            status=task_in.status.value,
            priority=task_in.priority,
            due_date=task_in.due_date,
            owner_id=current_user.id,
        )
        self.db.commit()
        self.db.refresh(task)
        return task

    def get_task(self, *, task_id: int, current_user: User) -> Task:
        return self._get_task_for_user(task_id, current_user)

    def update_task(
        self,
        *,
        task_id: int,
        task_in: TaskUpdate,
        current_user: User,
    ) -> Task:
        task = self._get_task_for_user(task_id, current_user)
        updates = task_in.model_dump(exclude_unset=True)
        if "status" in updates and updates["status"] is not None:
            updates["status"] = updates["status"].value

        for field, value in updates.items():
            setattr(task, field, value)

        self.tasks.save(task)
        self.db.commit()
        self.db.refresh(task)
        return task

    def delete_task(self, *, task_id: int, current_user: User) -> None:
        task = self._get_task_for_user(task_id, current_user)
        for attachment in task.attachments:
            delete_file(attachment.path)

        self.tasks.delete(task)
        self.db.commit()

    async def upload_attachment(
        self,
        *,
        task_id: int,
        current_user: User,
        file: UploadFile,
    ) -> Attachment:
        task = self._get_task_for_user(task_id, current_user)
        saved = await save_upload_file(file, task_id=task.id)

        attachment = self.attachments.create(
            filename=saved.filename,
            stored_name=saved.stored_name,
            content_type=saved.content_type,
            size=saved.size,
            path=str(saved.path),
            task_id=task.id,
            uploader_id=current_user.id,
        )
        self.db.commit()
        self.db.refresh(attachment)
        return attachment

    def list_attachments(self, *, task_id: int, current_user: User) -> list[Attachment]:
        task = self._get_task_for_user(task_id, current_user)
        return list(task.attachments)

    def get_attachment_download(
        self,
        *,
        task_id: int,
        attachment_id: int,
        current_user: User,
    ) -> tuple[Attachment, Path]:
        self._get_task_for_user(task_id, current_user)
        attachment = self._get_attachment_for_task(attachment_id, task_id)

        file_path = Path(attachment.path)
        if not file_path.exists():
            raise NotFoundError("Attachment file missing")

        return attachment, file_path

    def delete_attachment(
        self,
        *,
        task_id: int,
        attachment_id: int,
        current_user: User,
    ) -> None:
        self._get_task_for_user(task_id, current_user)
        attachment = self._get_attachment_for_task(attachment_id, task_id)

        delete_file(attachment.path)
        self.attachments.delete(attachment)
        self.db.commit()

    def _get_task_for_user(self, task_id: int, user: User) -> Task:
        task = self.tasks.get_by_id(task_id)
        if task is None:
            raise NotFoundError("Task not found")

        if not user.is_admin and task.owner_id != user.id:
            raise NotFoundError("Task not found")

        return task

    def _get_attachment_for_task(self, attachment_id: int, task_id: int) -> Attachment:
        attachment = self.attachments.get_by_id(attachment_id)
        if attachment is None or attachment.task_id != task_id:
            raise NotFoundError("Attachment not found")

        return attachment
