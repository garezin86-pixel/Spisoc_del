# src/services/client_service.py
import structlog
from fastapi import HTTPException

from src.models.client import ClientModel, ContactModel
from src.models.user import UserModel, UserRole
from src.repositories.client_repository import ClientRepository
from src.repositories.users_repository import UserRepository
from src.schemas.client import ClientCreate, ClientUpdate, ContactCreate, ContactUpdate

logger = structlog.get_logger()


def _is_manager(user: UserModel) -> bool:
    return user.role in (UserRole.admin, UserRole.manager)


class ClientService:
    """Сервис клиентов и контактов.

    Правила доступа:
    - Читать клиентов и контакты могут все пользователи компании.
    - Создавать клиента: любой пользователь компании (ответственным становится он сам; назначить другого
      ответственного при создании — только admin и manager).
    - Править клиента и вести его контакты: admin, manager и ответственный за клиента.
    - Менять ответственного (owner_id): только admin и manager.
    - Удалять клиента: admin и manager (мягко, вместе с контактами).

    Чужой клиент (другая компания) неотличим от несуществующего: 404.
    """

    def __init__(self, client_repo: ClientRepository, user_repo: UserRepository):
        self.client_repo = client_repo
        self.user_repo = user_repo

    # ── проверки ─────────────────────────────────────────────────────────────
    @staticmethod
    def _require_manager(user: UserModel, detail: str) -> None:
        if not _is_manager(user):
            raise HTTPException(403, detail)

    @staticmethod
    def _require_can_edit(client: ClientModel, user: UserModel) -> None:
        if _is_manager(user) or client.owner_id == user.id:
            return
        raise HTTPException(403, "Править клиента могут admin, manager и ответственный за клиента")

    @staticmethod
    def _check_person_fields(client_type: str, birth_date, gender) -> None:
        """Дата рождения и пол есть только у частного лица (B2C)."""
        if client_type != "person" and (birth_date is not None or gender is not None):
            raise HTTPException(422, "Дата рождения и пол указываются только для частного лица (B2C)")

    async def _require_owner_exists(self, owner_id: int) -> None:
        # get_by_id идёт через scoped-сессию: пользователь другой компании → None.
        if await self.user_repo.get_by_id(owner_id) is None:
            raise HTTPException(404, "Пользователь не найден")

    async def _get_client_or_404(self, client_id: int) -> ClientModel:
        client = await self.client_repo.get_by_id(client_id)
        if client is None:
            raise HTTPException(404, "Клиент не найден")
        return client

    # ── клиенты ──────────────────────────────────────────────────────────────
    async def create_client(self, data: ClientCreate, current_user: UserModel) -> ClientModel:
        if data.owner_id not in (None, current_user.id) and not _is_manager(current_user):
            raise HTTPException(403, "Назначить другого ответственного могут admin и manager")
        self.client_repo.set_audit_user(current_user.id)

        self._check_person_fields(data.client_type, data.birth_date, data.gender)
        owner_id = data.owner_id if data.owner_id is not None else current_user.id
        if data.owner_id is not None:
            await self._require_owner_exists(owner_id)

        client = ClientModel(
            name=data.name,
            client_type=data.client_type,
            status=data.status,
            birth_date=data.birth_date,
            gender=data.gender,
            phone=data.phone,
            email=data.email,
            address=data.address,
            notes=data.notes,
            owner_id=owner_id,
            next_contact_at=data.next_contact_at,
        )
        created = await self.client_repo.create(client)
        await logger.ainfo("client_created", client_id=created.id, user_id=current_user.id)
        return created

    async def get_clients(
        self,
        search: str | None,
        offset: int,
        limit: int,
        contact_due: bool = False,
        owner_id: int | None = None,
        client_type: str | None = None,
        status: str | None = None,
    ) -> tuple[list[ClientModel], int]:
        return await self.client_repo.list_clients(search, offset, limit, contact_due, owner_id, client_type, status)

    async def get_status_counts(
        self,
        search: str | None = None,
        contact_due: bool = False,
        owner_id: int | None = None,
        client_type: str | None = None,
    ) -> dict[str, int]:
        return await self.client_repo.status_counts(search, contact_due, owner_id, client_type)

    async def get_client(self, client_id: int) -> ClientModel:
        return await self._get_client_or_404(client_id)

    async def update_client(self, client_id: int, data: ClientUpdate, current_user: UserModel) -> ClientModel:
        client = await self._get_client_or_404(client_id)
        self._require_can_edit(client, current_user)
        self.client_repo.set_audit_user(current_user.id)

        changes = data.model_dump(exclude_unset=True)
        if "owner_id" in changes:
            if not _is_manager(current_user):
                raise HTTPException(403, "Менять ответственного может только admin или manager")
            if changes["owner_id"] is not None:
                await self._require_owner_exists(changes["owner_id"])

        new_type = changes.get("client_type", client.client_type)
        self._check_person_fields(new_type, changes.get("birth_date"), changes.get("gender"))
        if new_type != "person":  # переход в компанию стирает данные частного лица — у компании их быть не должно
            changes["birth_date"] = None
            changes["gender"] = None
        if "next_contact_at" in changes and changes["next_contact_at"] != client.next_contact_at:
            client.next_contact_notified_at = None  # новая дата — новое напоминание
        for field, value in changes.items():
            setattr(client, field, value)

        updated = await self.client_repo.update(client)
        await logger.ainfo("client_updated", client_id=client_id, user_id=current_user.id)
        return updated

    async def delete_client(self, client_id: int, current_user: UserModel) -> dict:
        client = await self._get_client_or_404(client_id)
        self._require_manager(current_user, "Удалять клиентов могут admin и manager")
        self.client_repo.set_audit_user(current_user.id)

        await self.client_repo.soft_delete(client)
        await logger.ainfo("client_deleted", client_id=client_id, user_id=current_user.id)
        return {"message": f"Client {client_id} deleted"}

    # ── контакты ─────────────────────────────────────────────────────────────
    async def get_contacts(self, client_id: int) -> list[ContactModel]:
        await self._get_client_or_404(client_id)
        return await self.client_repo.list_contacts(client_id)

    async def create_contact(self, client_id: int, data: ContactCreate, current_user: UserModel) -> ContactModel:
        client = await self._get_client_or_404(client_id)
        self._require_can_edit(client, current_user)
        self.client_repo.set_audit_user(current_user.id)

        contact = ContactModel(
            client_id=client_id,
            name=data.name,
            position=data.position,
            phone=data.phone,
            email=data.email,
            notes=data.notes,
        )
        created = await self.client_repo.create_contact(contact)
        await logger.ainfo("contact_created", contact_id=created.id, client_id=client_id, user_id=current_user.id)
        return created

    async def _get_contact_or_404(self, client_id: int, contact_id: int) -> ContactModel:
        contact = await self.client_repo.get_contact(client_id, contact_id)
        if contact is None:
            raise HTTPException(404, "Контакт не найден")
        return contact

    async def update_contact(
        self, client_id: int, contact_id: int, data: ContactUpdate, current_user: UserModel
    ) -> ContactModel:
        client = await self._get_client_or_404(client_id)
        self._require_can_edit(client, current_user)
        contact = await self._get_contact_or_404(client_id, contact_id)
        self.client_repo.set_audit_user(current_user.id)

        for field, value in data.model_dump(exclude_unset=True).items():
            setattr(contact, field, value)

        updated = await self.client_repo.update_contact(contact)
        await logger.ainfo("contact_updated", contact_id=contact_id, client_id=client_id, user_id=current_user.id)
        return updated

    async def delete_contact(self, client_id: int, contact_id: int, current_user: UserModel) -> dict:
        client = await self._get_client_or_404(client_id)
        self._require_can_edit(client, current_user)
        contact = await self._get_contact_or_404(client_id, contact_id)
        self.client_repo.set_audit_user(current_user.id)

        await self.client_repo.soft_delete_contact(contact)
        await logger.ainfo("contact_deleted", contact_id=contact_id, client_id=client_id, user_id=current_user.id)
        return {"message": f"Contact {contact_id} deleted"}
