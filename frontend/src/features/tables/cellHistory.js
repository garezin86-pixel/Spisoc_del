// История изменений ячейки: подписи для окна «История изменений». Чистая логика без React.
import { formatCell } from "./tableLogic";

const isBlank = value => value === null || value === undefined || value === "";

/** Значение для показа: название вместо номера у связей, «—» у пустого, формат колонки у остальных. */
export function displayValue(value, label, column) {
    if (isBlank(value)) return "—";
    if (label) return label;
    if (column.type === "user" || column.type === "client" || column.type === "deal") return `#${value}`;
    return formatCell(value, column) || "—";
}

/** Что произошло: заполнили, очистили или заменили значение. */
export function changeVerb(item) {
    if (isBlank(item.old) && !isBlank(item.new)) return "Задано";
    if (!isBlank(item.old) && isBlank(item.new)) return "Очищено";
    return "Изменено";
}

export function describeChange(item, column) {
    return {
        verb: changeVerb(item),
        from: displayValue(item.old, item.old_label, column),
        to: displayValue(item.new, item.new_label, column),
    };
}

export function formatWhen(iso) {
    const date = iso ? new Date(iso) : null;
    if (!date || Number.isNaN(date.getTime())) return "";
    return date.toLocaleString("ru-RU", { dateStyle: "medium", timeStyle: "short" });
}

/** Кто изменил: имя, а у изменений без пользователя (фоновая задача, бот) — «система». */
export const actorName = item => item.user_name ?? "система";
