from enum import Enum
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, Boolean, Index, String, UniqueConstraint, exists
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.db import Base
from src.models.group import user_group
from src.models.mixins import TenantMixin

if TYPE_CHECKING:
    from src.models.attachment_model import AttachmentModel
    from src.models.comment import CommentModel
    from src.models.group import GroupModel
    from src.models.personal_access_token import PersonalAccessTokenModel
    from src.models.project import ProjectModel
    from src.models.push_subscription import PushSubscriptionModel
    from src.models.two_factor_recovery_code import TwoFactorRecoveryCodeModel
    from src.models.webhook import WebhookModel
    from src.models.workspace import WorkspaceModel


class UserRole(str, Enum):
    admin = "admin"
    manager = "manager"
    user = "user"

    def __str__(self) -> str:
        return self.value


class UserModel(TenantMixin, Base):
    __tablename__ = "users"
    # Разрешает обычные (без Mapped[]) аннотации на этом классе — нужно для
    # pat_scope ниже, который специально НЕ должен быть колонкой БД.
    # См. https://sqlalche.me/e/20/zlpr
    __allow_unmapped__ = True

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str]  # уникален только внутри workspace — см. __table_args__
    password_hash: Mapped[str]
    role: Mapped[str] = mapped_column(String, default=UserRole.user)
    # Доступ в SQLAdmin (см. src/admin/views/admin_auth.py) — НЕ то же самое,
    # что role == "admin". role="admin" означает "админ своего workspace"
    # (может редактировать чужие задачи, управлять своей командой — см.
    # src/services/permissions.py), а is_platform_admin — доступ к сырому
    # CRUD по ВСЕМ workspace сразу. Каждая новая компания при регистрации
    # получает своего role="admin", но is_platform_admin у него всегда
    # False: это поле никогда не выставляется через API/регистрацию/инвайты,
    # только вручную в БД. См. миграцию f5a6b7c8d9e0 (backfill для тех, кто
    # был admin ещё в однотенантной версии — они и раньше имели доступ в
    # SQLAdmin, здесь ничего не меняется по факту, только явно называется).
    is_platform_admin: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, server_default="false")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    telegram_id: Mapped[int | None] = mapped_column(BigInteger, unique=True, nullable=True)
    # Токен для подписки на iCal-фид дедлайнов (см. src/routers/calendar_router.py).
    # Отдельный от PAT и JWT намеренно: календарные приложения (Google
    # Calendar, Outlook) периодически САМИ дёргают URL по расписанию и не
    # умеют слать заголовок Authorization — единственный практичный вариант
    # аутентификации для них — токен прямо в URL как query-параметр.
    # Поэтому у него узкое назначение (только чтение .ics, ничего больше) и
    # свой независимый жизненный цикл — скомпрометированный/утёкший токен
    # достаточно перевыпустить, не трогая PAT/пароль.
    calendar_feed_token: Mapped[str | None] = mapped_column(String(64), unique=True, index=True, nullable=True)
    # TOTP для двухфакторной аутентификации при веб-входе (см.
    # src/services/two_factor_service.py). totp_secret хранится в открытом
    # виде (не хэш!) — сервер должен уметь СЧИТАТЬ текущий код сам, чтобы
    # сверить его с тем, что ввёл пользователь, а из хэша код не
    # восстановить. Это тот же принцип, что и у webhook.secret — секрет,
    # который нужен нам для вычислений, а не для проверки хэша.
    # totp_enabled=False, пока secret не подтверждён первым верным кодом
    # (см. TwoFactorService.confirm_setup) — так что наличие totp_secret
    # само по себе ещё не значит, что 2FA реально требуется при входе.
    totp_secret: Mapped[str | None] = mapped_column(String(64), nullable=True)
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, server_default="false")
    # Отдельный от username логин для входа (см. src/utils/login_generator.py).
    # username остаётся как есть — используется везде в интерфейсе как
    # отображаемое имя (карточки задач, комментарии, уведомления), его не
    # трогаем. login — чистый, короткий, транслитерированный идентификатор
    # специально для входа и @упоминаний в комментариях. Nullable — у
    # пользователей, созданных до этой фичи, login не проставлен, и вход у
    # них по-прежнему идёт по username (см. AuthService.login).
    login: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    # Пароль сгенерирован автоматически и прислан текстом в Telegram —
    # просим сменить при первом же веб-входе, чтобы не полагаться на то,
    # что чат с ботом защищён так же, как обычный пароль, придуманный самим
    # пользователем.
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, server_default="false")

    # ── Профиль ──────────────────────────────────────────────────────────
    # Должность — просто текст, без справочника/enum: для команды в
    # несколько человек отдельная сущность "должности" была бы overkill.
    position: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # Тот же паттерн storage_key/storage_url, что и у AttachmentModel — key
    # нужен для удаления файла из R2/локального стораджа, url — публичная
    # ссылка (пусто для local storage, см. LocalStorageService.upload).
    avatar_storage_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    avatar_storage_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)

    # НЕ колонка БД — обычный Python-атрибут инстанса, выставляется в
    # authenticate_by_pat()/get_current_user() на время одного запроса, когда
    # аутентификация прошла по PAT-токену (см. src/services/pat_service.py и
    # src/core/dependencies.py:_enforce_pat_scope). None — либо JWT-сессия
    # (полный доступ), либо PAT ещё не проверялся.
    pat_scope: str | None = None

    assigned_tasks = relationship("SpisokModel", foreign_keys="[SpisokModel.user_id]", back_populates="user")
    authored_tasks = relationship(
        "SpisokModel",
        foreign_keys="[SpisokModel.author_id]",
        back_populates="author",
        cascade="all, delete",
    )
    groups: Mapped[list["GroupModel"]] = relationship(secondary=user_group, back_populates="users", lazy="selectin")
    comments: Mapped[list["CommentModel"]] = relationship(back_populates="user")

    # Relationships
    notification_settings = relationship("NotificationSettingsModel", back_populates="user", uselist=False)

    notification_logs = relationship("NotificationLogModel", back_populates="user", cascade="all, delete-orphan")
    personal_access_tokens: Mapped[list["PersonalAccessTokenModel"]] = relationship(
        "PersonalAccessTokenModel",
        back_populates="user",
        cascade="all, delete-orphan",
    )
    push_subscriptions: Mapped[list["PushSubscriptionModel"]] = relationship(
        "PushSubscriptionModel",
        back_populates="user",
        cascade="all, delete-orphan",
    )
    webhooks: Mapped[list["WebhookModel"]] = relationship(
        "WebhookModel",
        back_populates="user",
        cascade="all, delete-orphan",
    )
    attachments: Mapped[list["AttachmentModel"]] = relationship(
        "AttachmentModel",
        back_populates="uploader",
    )
    two_factor_recovery_codes: Mapped[list["TwoFactorRecoveryCodeModel"]] = relationship(
        "TwoFactorRecoveryCodeModel",
        back_populates="user",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        Index("ix_users_telegram_active", "telegram_id", "is_active"),
        # Совпадает с миграцией e4f5a6b7c8d9: username уникален в пределах workspace.
        UniqueConstraint("workspace_id", "username", name="uq_users_workspace_username"),
    )

    # Не selectin: жадная загрузка тянула каскадом все задачи проектов при каждой загрузке пользователя/проекта/тега
    # (на 60 000 задач в проектах обычный запрос занимал секунды). Нужное грузится запросами:
    # ProjectRepository.task_counts, recent_tasks, has_task_assigned.
    owned_projects: Mapped[list["ProjectModel"]] = relationship(
        "ProjectModel",
        foreign_keys="[ProjectModel.owner_id]",
        back_populates="owner",
        lazy="select",
    )
    projects: Mapped[list["ProjectModel"]] = relationship(
        "ProjectModel",
        secondary="project_member",
        back_populates="members",
        lazy="select",
    )

    # Компания пользователя. Грузится тем же запросом, что и сам пользователь
    # (joined), чтобы проверка «компания не отключена» не стоила лишнего
    # обращения к БД на каждый HTTP-запрос и апдейт бота.
    workspace: Mapped["WorkspaceModel"] = relationship("WorkspaceModel", lazy="joined", innerjoin=True, viewonly=True)

    @hybrid_property
    def workspace_is_active(self) -> bool:
        """Компания пользователя не отключена (workspaces.is_active).

        Отдельно от is_active: тот означает «заблокирован этот человек», а этот —
        «отключена вся его компания». Обе проверки обязательны везде, где
        решается, можно ли пользователю входить/получать данные.
        Если компания почему-то не загружена (объект только что создан в
        сессии) — считаем активной: все проверки доступа работают с
        пользователем, свежезагруженным из БД, где компания подгружена всегда.
        """
        ws = self.__dict__.get("workspace")
        return True if ws is None else bool(ws.is_active)

    @workspace_is_active.inplace.expression
    @classmethod
    def _workspace_is_active_expression(cls):
        from src.models.workspace import WorkspaceModel

        return exists().where(WorkspaceModel.id == cls.workspace_id, WorkspaceModel.is_active.is_(True))

    def __str__(self):
        return f"{self.username}"
