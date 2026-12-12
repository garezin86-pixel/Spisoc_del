import { AuthExpiredError } from "../api";

// Конец сессии определяем по статусу ответа, а не по тексту сообщения: раньше App.jsx искал в message подстроки
// «401», «403», «invalid», и любой detail со словом invalid разлогинивал пользователя, а настоящий 401 с
// текстом «Invalid or expired token» (заглавная I) под проверку не попадал.
// 403 — «нет прав на действие», а не конец сессии.
export function isSessionError(err) {
    return err instanceof AuthExpiredError || err?.status === 401;
}

// Сообщение о неудачной ЗАГРУЗКЕ данных: различает «нет доступа», «сервер упал», «нет связи» и прочее —
// чтобы 403/500/обрыв сети не выглядели как пустой список.
export function loadErrorMessage(what, err) {
    const status = err?.status;
    if (status === 403) return `Нет доступа: не удалось загрузить ${what}.`;
    if (status >= 500) return `Сервер не смог загрузить ${what} (ошибка ${status}). Попробуйте позже.`;
    if (status == null) return `Нет связи с сервером: не удалось загрузить ${what}.`;
    return `Не удалось загрузить ${what}: ${err.message}`;
}
