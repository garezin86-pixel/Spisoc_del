import logging
from datetime import datetime, timedelta, timezone

import structlog

from src.bot.setup import get_bot

# Платформенный путь (все компании, нет пользовательского контекста): сессии помечены platform, strict их пропускает.
from src.db import get_platform_session_maker as get_session_maker
from src.db.unit_of_work import UnitOfWork
from src.repositories.client_repository import ClientRepository
from src.repositories.scheduled_event_repository import ScheduledEventRepository
from src.services.reminders.messages import (
    contact_due_text,
    deadline_1h_text,
    deadline_24h_text,
    event_reminder_text,
    group_assigned_text,
    overdue_text,
    weekly_report_text,
)
from src.services.reminders.sender import NotificationSender

logger = logging.getLogger(__name__)
event_logger = structlog.get_logger()

WINDOW = timedelta(minutes=10)
EVENT_REMINDER_LEAD = timedelta(minutes=30)  # за сколько до начала напоминать о встрече/звонке


async def _log_notification(
    uow,
    *,
    user_id: int,
    notification_type: str,
    content: str,
    success: bool,
    error: str | None = None,
    task_id: int | None = None,
) -> None:
    await uow.notifications.create_log(
        user_id=user_id,
        notification_type=notification_type,
        task_id=task_id,
        content=content[:2000],
        success=success,
        error=error,
    )


async def _send_task_and_log(
    uow,
    sender: NotificationSender,
    user,
    task,
    notification_type: str,
    text: str,
) -> bool:
    success, error = await sender.send_task(
        user,
        task,
        text,
        notification_type=notification_type,
    )
    await _log_notification(
        uow,
        user_id=user.id,
        task_id=task.id,
        notification_type=notification_type,
        content=text,
        success=success,
        error=error,
    )
    return success


async def _send_plain_and_log(
    uow,
    sender: NotificationSender,
    user,
    notification_type: str,
    text: str,
) -> bool:
    success, error = await sender.send(user, text)
    await _log_notification(
        uow,
        user_id=user.id,
        notification_type=notification_type,
        content=text,
        success=success,
        error=error,
    )
    return success


async def _send_deadline_reminders(
    *,
    hours_before: int,
    notification_type: str,
    settings_field: str,
    message_factory,
) -> int:
    session_maker = get_session_maker()
    sender = NotificationSender(get_bot())
    sent = 0

    async with UnitOfWork(session_maker) as uow:
        now = datetime.now(timezone.utc)
        target = now + timedelta(hours=hours_before)
        tasks = await uow.tasks.get_tasks_by_deadline_window(
            target - WINDOW,
            target + WINDOW,
        )

        for task in tasks:
            user = task.user
            # Пользователи отключённой компании напоминаний не получают.
            if not user or not user.telegram_id or not user.workspace_is_active:
                continue

            settings = await uow.notification_settings.get_by_user(user.id)
            if settings and not getattr(settings, settings_field, True):
                continue

            if await uow.notifications.check_already_sent(
                user.id,
                task.id,
                notification_type,
            ):
                continue

            text = message_factory(task)
            await _send_task_and_log(uow, sender, user, task, notification_type, text)
            sent += 1

        await uow.commit()

    return sent


async def remind_contact_due() -> None:
    """«Связаться снова»: ответственному за клиента — напоминание, когда наступила дата следующего контакта.

    Раз в клиента: после успешной отправки ставится next_contact_notified_at (сбрасывается при смене даты).
    Не отправилось (нет Telegram, ошибка) — следующий прогон попробует снова; отключённая компания, заблокированный
    пользователь и выключенная настройка notify_contact_due напоминаний не получают.
    """
    await event_logger.ainfo("reminder_job_started", type="contact_due")
    session_maker = get_session_maker()
    sender = NotificationSender(get_bot())
    sent = 0

    async with UnitOfWork(session_maker) as uow:
        now = datetime.now(timezone.utc)
        today = now.date()
        for client, owner in await ClientRepository(uow.session).get_due_for_reminder(today):
            if not owner.telegram_id or not owner.is_active or not owner.workspace_is_active:
                continue
            settings = await uow.notification_settings.get_by_user(owner.id)
            if settings and not settings.notify_contact_due:
                continue
            if await _send_plain_and_log(uow, sender, owner, "contact_due", contact_due_text(client, today)):
                client.next_contact_notified_at = now
                sent += 1
        await uow.commit()

    logger.info("contact_due: отправлено %d", sent)
    await event_logger.ainfo("reminder_job_finished", type="contact_due", count=sent)


async def remind_event_upcoming() -> None:
    """Встреча или звонок скоро начнётся: ответственному за событие — напоминание за EVENT_REMINDER_LEAD.

    Раз на событие: после успешной отправки ставится reminded_at (сбрасывается при переносе времени и возврате
    отменённого в planned). Не отправилось (нет Telegram, ошибка) — следующий прогон попробует снова, пока событие
    не началось; отключённая компания, заблокированный пользователь и выключенная настройка notify_event_reminder
    напоминаний не получают. Событие, созданное менее чем за EVENT_REMINDER_LEAD до начала, напомнит со следующим
    прогоном (раз в 5 минут).
    """
    await event_logger.ainfo("reminder_job_started", type="event_reminder")
    session_maker = get_session_maker()
    sender = NotificationSender(get_bot())
    sent = 0

    async with UnitOfWork(session_maker) as uow:
        now = datetime.now(timezone.utc)
        for event, client_name, assignee in await ScheduledEventRepository(uow.session).get_due_for_reminder(
            now, EVENT_REMINDER_LEAD
        ):
            if not assignee.telegram_id or not assignee.is_active or not assignee.workspace_is_active:
                continue
            settings = await uow.notification_settings.get_by_user(assignee.id)
            if settings and not settings.notify_event_reminder:
                continue
            text = event_reminder_text(event, client_name, now)
            if await _send_plain_and_log(uow, sender, assignee, "event_reminder", text):
                event.reminded_at = now
                sent += 1
        await uow.commit()

    logger.info("event_reminder: отправлено %d", sent)
    await event_logger.ainfo("reminder_job_finished", type="event_reminder", count=sent)


async def remind_deadline_24h() -> None:
    await event_logger.ainfo("reminder_job_started", type="deadline_24h")
    logger.info("Проверка дедлайнов (24 h)...")
    sent = await _send_deadline_reminders(
        hours_before=24,
        notification_type="deadline_24h",
        settings_field="notify_deadline_24h",
        message_factory=deadline_24h_text,
    )
    logger.info("deadline_24h: отправлено %d", sent)
    await event_logger.ainfo(
        "reminder_job_finished",
        type="deadline_24h",
        count=sent,
    )


async def remind_deadline_1h() -> None:
    await event_logger.ainfo("reminder_job_started", type="deadline_1h")
    logger.info("Проверка дедлайнов (1 h)...")
    sent = await _send_deadline_reminders(
        hours_before=1,
        notification_type="deadline_1h",
        settings_field="notify_deadline_1h",
        message_factory=deadline_1h_text,
    )
    logger.info("deadline_1h: отправлено %d", sent)
    await event_logger.ainfo(
        "reminder_job_finished",
        type="deadline_1h",
        count=sent,
    )


async def notify_overdue() -> None:
    await event_logger.ainfo("reminder_job_started", type="overdue")
    logger.info("Проверка просроченных задач...")
    session_maker = get_session_maker()
    sender = NotificationSender(get_bot())
    sent = 0
    # total_overdue_counts — ВСЕ активные просрочки пользователя в этом
    # прогоне джобы, независимо от того, ушёл ли новый текст (см. ниже).
    # Голосовое уведомление должно приходить бонусом на каждом прогоне, пока
    # у пользователя есть хоть одна просроченная задача — а не только когда
    # появляется новая, иначе оно молчит все 24 часа между отправками текста
    # (см. check_already_sent(..., hours_back=24) для текстового канала).
    total_overdue_counts: dict[int, int] = {}
    users_by_id = {}

    async with UnitOfWork(session_maker) as uow:
        now = datetime.now(timezone.utc)
        tasks = await uow.tasks.get_overdue_tasks(now)

        for task in tasks:
            user = task.user
            # Пользователи отключённой компании напоминаний не получают.
            if not user or not user.telegram_id or not user.workspace_is_active:
                continue

            settings = await uow.notification_settings.get_by_user(user.id)
            if settings and not settings.notify_overdue:
                continue

            # Считаем ЛЮБУЮ активную просрочку пользователя — до проверки
            # текстовой дедупликации, чтобы голосовой канал не зависел от неё.
            total_overdue_counts[user.id] = total_overdue_counts.get(user.id, 0) + 1
            users_by_id[user.id] = user

            if await uow.notifications.check_already_sent(
                user.id,
                task.id,
                "overdue",
                hours_back=24,
            ):
                continue

            text = overdue_text(task)
            await _send_task_and_log(uow, sender, user, task, "overdue", text)
            sent += 1

        await uow.commit()

        # Агрегированные каналы поверх Telegram — после того, как все текстовые
        # уже ушли и закоммичены. Идём по ВСЕМ пользователям с активной
        # просрочкой (total_overdue_counts), а не только по тем, кому только
        # что ушёл новый текст.
        for user_id, count in total_overdue_counts.items():
            user = users_by_id[user_id]
            phrase = _overdue_count_phrase(count)

            # Голосовое — только если явно включена настройка (opt-in,
            # см. NotificationSettingsModel.voice_notifications_enabled).
            settings = await uow.notification_settings.get_by_user(user_id)
            if settings and settings.voice_notifications_enabled:
                success, error = await sender.send_voice(user, phrase, notification_type="voice_overdue")
                if not success:
                    await event_logger.awarning("voice_overdue_failed", user_id=user_id, error=error)

            # Веб-push — независимый канал, не завязан на voice-настройку.
            # Best-effort: если VAPID не настроен или подписок нет, просто
            # ничего не произойдёт (см. send_push_to_user).
            from src.repositories.push_repository import PushRepository
            from src.services.push_service import send_push_to_user

            await send_push_to_user(
                PushRepository(uow.session),
                user_id,
                title="Просроченные задачи",
                body=phrase,
                url="/tasks",
            )

    logger.info("overdue: отправлено %d", sent)
    await event_logger.ainfo("reminder_job_finished", type="overdue", count=sent)


def _overdue_count_phrase(count: int) -> str:
    """Склонение "задача/задачи/задач" для голосовой фразы."""
    if count % 10 == 1 and count % 100 != 11:
        word = "просроченная задача"
    elif 2 <= count % 10 <= 4 and not (12 <= count % 100 <= 14):
        word = "просроченные задачи"
    else:
        word = "просроченных задач"
    return f"У вас {count} {word}."


async def send_weekly_report() -> None:
    await event_logger.ainfo("reminder_job_started", type="weekly_report")
    logger.info("Отправка еженедельной сводки...")
    session_maker = get_session_maker()
    sender = NotificationSender(get_bot())
    sent = 0

    async with UnitOfWork(session_maker) as uow:
        users = await uow.notification_settings.get_users_with_weekly_report()

        for user in users:
            if not user.telegram_id:
                continue

            now = datetime.now(timezone.utc)
            week_end = now + timedelta(days=7)
            upcoming = await uow.tasks.get_tasks_by_deadline_window(
                now,
                week_end,
                user_id=user.id,
            )
            overdue = await uow.tasks.get_overdue_tasks(now, user_id=user.id)

            text = weekly_report_text(upcoming, overdue)
            await _send_plain_and_log(uow, sender, user, "weekly_report", text)
            sent += 1

        await uow.commit()

    logger.info("weekly_report: отправлено %d", sent)
    await event_logger.ainfo(
        "reminder_job_finished",
        type="weekly_report",
        count=sent,
    )


async def notify_group_assigned(user_id: int, group_id: int, group_name: str) -> None:
    logger.info("Уведомление о назначении на группу: user=%s, group=%s", user_id, group_id)
    session_maker = get_session_maker()
    sender = NotificationSender(get_bot())

    async with UnitOfWork(session_maker) as uow:
        user = await uow.users.get_by_id(user_id)
        if not user or not user.telegram_id or not user.workspace_is_active:
            logger.warning("User %s has no telegram_id or company is disabled", user_id)
            return

        settings = await uow.notification_settings.get_by_user(user.id)
        if settings and not getattr(settings, "notify_group_assigned", True):
            return

        if await uow.notifications.check_already_sent(
            user.id,
            None,
            "group_assigned",
            hours_back=1,
        ):
            return

        text = group_assigned_text(group_name)
        await _send_plain_and_log(uow, sender, user, "group_assigned", text)
        await uow.commit()
