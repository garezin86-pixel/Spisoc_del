# src/services/table_discussion_service.py
"""Комментарии и файлы в строках своих таблиц. Читают все, кто видит таблицу; добавляют те, кто вправе менять строки.
Файлы идут через то же хранилище и с тем же лимитом, что вложения задач."""

import structlog
from fastapi import HTTPException, UploadFile
from sqlalchemy import func, select

from src.models.user import UserModel
from src.models.user_custom_table import (
    UserCustomTableModel,
    UserCustomTableRowModel,
    UserTableCommentModel,
    UserTableFileModel,
)
from src.schemas.user_custom_table import RowComment, RowDiscussion, RowFile
from src.services.active_storage import storage
from src.services.user_custom_table_service import UserCustomTableService

logger = structlog.get_logger()

MAX_FILE_SIZE_MB = 20  # как у вложений задач
MAX_FILE_SIZE_BYTES = MAX_FILE_SIZE_MB * 1024 * 1024
MAX_FILES_PER_ROW = 20
MAX_COMMENTS_SHOWN = 200


class TableDiscussionService:
    def __init__(self, tables: UserCustomTableService):
        self.tables = tables
        self.session = tables.repo.session

    async def _row(self, table_id: int, row_id: int, user: UserModel, write: bool) -> UserCustomTableModel:
        """Таблица доступна (для записи — на правку строк, и не в архиве), строка в ней жива."""
        if write:
            table = await self.tables.get_table_for_row_edit(table_id, user)
        else:
            table = await self.tables.get_visible_table(table_id, user)
        row = UserCustomTableRowModel
        found = await self.session.execute(
            select(row.id).where(row.id == row_id, row.table_id == table.id, row.not_deleted_filter())
        )
        if found.first() is None:
            raise HTTPException(404, "Строка не найдена")
        return table

    async def get(self, table_id: int, row_id: int, user: UserModel) -> RowDiscussion:
        table = await self._row(table_id, row_id, user, write=False)
        try:
            await self.tables.get_table_for_row_edit(table.id, user)
            can_write = True
        except HTTPException:
            can_write = False
        manage = await self.tables.can_manage(table, user)
        comment, file = UserTableCommentModel, UserTableFileModel
        comments = await self.session.execute(
            select(comment, UserModel.username)
            .outerjoin(UserModel, UserModel.id == comment.author_id)
            .where(comment.row_id == row_id)
            .order_by(comment.id.desc())
            .limit(MAX_COMMENTS_SHOWN)
        )
        files = await self.session.execute(
            select(file, UserModel.username)
            .outerjoin(UserModel, UserModel.id == file.uploaded_by)
            .where(file.row_id == row_id)
            .order_by(file.id)
        )
        return RowDiscussion(
            can_write=can_write,
            comments=[
                RowComment(
                    id=c.id,
                    author_id=c.author_id,
                    author=name,
                    text=c.text,
                    created_at=c.created_at,
                    can_delete=can_write and (manage or c.author_id == user.id),
                )
                for c, name in reversed(comments.all())
            ],
            files=[
                RowFile(
                    id=f.id,
                    filename=f.filename,
                    file_size=f.file_size,
                    uploader=name,
                    created_at=f.created_at,
                    can_delete=can_write and (manage or f.uploaded_by == user.id),
                )
                for f, name in files.all()
            ],
        )

    async def add_comment(self, table_id: int, row_id: int, text: str, user: UserModel) -> None:
        await self._row(table_id, row_id, user, write=True)
        self.session.add(
            UserTableCommentModel(workspace_id=user.workspace_id, row_id=row_id, author_id=user.id, text=text)
        )
        await self.session.commit()

    async def _owned(self, model, item_id: int, row_id: int, table: UserCustomTableModel, user: UserModel, author: str):
        """Комментарий или файл этой строки, который пользователь вправе удалить (автор или управляющий)."""
        item = (
            await self.session.execute(select(model).where(model.id == item_id, model.row_id == row_id))
        ).scalar_one_or_none()
        if item is None:
            raise HTTPException(404, "Не найдено")
        if getattr(item, author) != user.id and not await self.tables.can_manage(table, user):
            raise HTTPException(403, "Удалить может автор или управляющий таблицей")
        return item

    async def delete_comment(self, table_id: int, row_id: int, comment_id: int, user: UserModel) -> None:
        table = await self._row(table_id, row_id, user, write=True)
        item = await self._owned(UserTableCommentModel, comment_id, row_id, table, user, "author_id")
        await self.session.delete(item)
        await self.session.commit()

    async def upload(self, table_id: int, row_id: int, upload: UploadFile, user: UserModel) -> None:
        table = await self._row(table_id, row_id, user, write=True)
        file = UserTableFileModel
        count = await self.session.execute(select(func.count(file.id)).where(file.row_id == row_id))
        if count.scalar_one() >= MAX_FILES_PER_ROW:
            raise HTTPException(409, f"В строке не больше {MAX_FILES_PER_ROW} файлов")
        content = await upload.read(MAX_FILE_SIZE_BYTES + 1)  # не читаем в память больше лимита
        if not content:
            raise HTTPException(422, "Файл пуст")
        if len(content) > MAX_FILE_SIZE_BYTES:
            raise HTTPException(413, f"Файл слишком большой. Максимальный размер: {MAX_FILE_SIZE_MB} MB")
        name = (upload.filename or "file").replace("\\", "/").rsplit("/", 1)[-1].strip()[-200:] or "file"
        key = storage.build_key(f"tables/{table.id}/{row_id}", name, workspace_id=user.workspace_id)
        url = await storage.upload(key, content, upload.content_type or "application/octet-stream")
        try:
            self.session.add(
                file(
                    workspace_id=user.workspace_id,
                    row_id=row_id,
                    uploaded_by=user.id,
                    filename=name,
                    file_size=len(content),
                    storage_key=key,
                    storage_url=url,
                )
            )
            await self.session.commit()
        except Exception:
            await storage.delete(key)  # в базу не записалось — в хранилище не оставляем
            raise

    async def file(self, table_id: int, row_id: int, file_id: int, user: UserModel) -> UserTableFileModel:
        await self._row(table_id, row_id, user, write=False)
        model = UserTableFileModel
        found = (
            await self.session.execute(select(model).where(model.id == file_id, model.row_id == row_id))
        ).scalar_one_or_none()
        if found is None:
            raise HTTPException(404, "Файл не найден")
        return found

    async def delete_file(self, table_id: int, row_id: int, file_id: int, user: UserModel) -> None:
        table = await self._row(table_id, row_id, user, write=True)
        item = await self._owned(UserTableFileModel, file_id, row_id, table, user, "uploaded_by")
        key = item.storage_key
        await self.session.delete(item)
        await self.session.commit()
        try:
            await storage.delete(key)
        except Exception as exc:  # запись уже удалена: мусор в хранилище не повод отвечать ошибкой
            await logger.awarning("table_file_delete_failed", error=str(exc))
