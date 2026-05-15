from sqlalchemy.orm import Session

from app.models.attachment import Attachment


class AttachmentRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_by_id(self, attachment_id: int) -> Attachment | None:
        return self.db.get(Attachment, attachment_id)

    def create(
        self,
        *,
        filename: str,
        stored_name: str,
        content_type: str | None,
        size: int,
        path: str,
        task_id: int,
        uploader_id: int,
    ) -> Attachment:
        attachment = Attachment(
            filename=filename,
            stored_name=stored_name,
            content_type=content_type,
            size=size,
            path=path,
            task_id=task_id,
            uploader_id=uploader_id,
        )
        self.db.add(attachment)
        return attachment

    def delete(self, attachment: Attachment) -> None:
        self.db.delete(attachment)

