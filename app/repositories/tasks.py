from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.task import Task


@dataclass(frozen=True)
class TaskListQuery:
    owner_id: int | None = None
    status: str | None = None
    q: str | None = None
    page: int = 1
    size: int = 20


class TaskRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_by_id(self, task_id: int) -> Task | None:
        return self.db.get(Task, task_id)

    def count(self, query: TaskListQuery) -> int:
        return (
            self.db.scalar(
                select(func.count())
                .select_from(Task)
                .where(*self._build_conditions(query))
            )
            or 0
        )

    def list_tasks(self, query: TaskListQuery) -> list[Task]:
        return list(
            self.db.scalars(
                select(Task)
                .where(*self._build_conditions(query))
                .order_by(Task.updated_at.desc(), Task.id.desc())
                .offset((query.page - 1) * query.size)
                .limit(query.size)
            ).all()
        )

    def create(
        self,
        *,
        title: str,
        description: str | None,
        status: str,
        priority: int,
        due_date: datetime | None,
        owner_id: int,
    ) -> Task:
        task = Task(
            title=title,
            description=description,
            status=status,
            priority=priority,
            due_date=due_date,
            owner_id=owner_id,
        )
        self.db.add(task)
        return task

    def save(self, task: Task) -> Task:
        self.db.add(task)
        return task

    def delete(self, task: Task) -> None:
        self.db.delete(task)

    def _build_conditions(self, query: TaskListQuery) -> list[Any]:
        conditions: list[Any] = []
        if query.owner_id is not None:
            conditions.append(Task.owner_id == query.owner_id)
        if query.status:
            conditions.append(Task.status == query.status)
        if query.q:
            like = f"%{query.q}%"
            conditions.append(or_(Task.title.ilike(like), Task.description.ilike(like)))
        return conditions
