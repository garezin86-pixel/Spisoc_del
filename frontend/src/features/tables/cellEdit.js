// Правка ячеек: что можно править, разбор введённого значения, сохранение с версией строки, очередь по строке,
// навигация клавишами. Без React и без браузера — покрыто тестами (cellEdit.test.js).

import { stripUnits } from "./columnKinds";

// Сервер может отдать время без пояса (это UTC): без «Z» браузер прочитал бы его как местное
const toDate = value => new Date(/(Z|[+-]\d\d:?\d\d)$/.test(value) ? value : `${value}Z`);
const pad = n => String(n).padStart(2, "0");
const localInput = value => {
    const d = toDate(value);
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
};
const ISO_TIME = /^\d{4}-\d\d-\d\dT/;

/** Какой редактор нужен колонке. null — колонку править нельзя (расчётные, служебное время). */
export function editorKind(column) {
    switch (column.type) {
        case "boolean": return "boolean";
        case "select": return "select";
        case "date": return "date";
        case "number": return "number";
        case "user": return "user";
        case "client":
        case "deal": return "id";
        case "text": return column.format === "long_text" ? "textarea" : "text";
        case "multiselect": return "multiselect";
        case "relation": return "relation";
        case "datetime": return column.editable ? "datetime" : null;
        default: return null;
    }
}

/**
 * Можно ли править ячейку. Сервер всё равно проверяет права сам; здесь — чтобы не предлагать заведомо невозможное:
 * колонка должна быть редактируемой и не «из другой записи», процессные поля — только admin и manager,
 * таблица не должна быть открыта только для чтения.
 */
export function isCellEditable(column, { canManage = false, canEditRows = true } = {}) {
    if (!canEditRows || !column.editable || column.linked) return false;
    if (column.manager_only && !canManage) return false;
    return editorKind(column) !== null;
}

/** Начальный текст в редакторе: числа с запятой, пусто — пустая строка. */
export function cellDraft(value, column) {
    if (value === null || value === undefined) return column.type === "multiselect" || column.type === "relation" ? [] : "";
    if (column.type === "multiselect" || column.type === "relation") return Array.isArray(value) ? value : [];
    if (column.type === "number") return String(value).replace(".", ",");
    if (column.type === "datetime") return localInput(String(value));
    return String(value);
}

/**
 * Введённое значение → то, что уйдёт на сервер. Пусто очищает ячейку (null). Ошибка — понятный текст.
 * Для флажка приходит уже true/false.
 */
export function parseCellInput(column, raw) {
    const kind = editorKind(column);
    if (kind === "boolean") return typeof raw === "boolean" ? { ok: true, value: raw } : { ok: false, error: "Нужно «Да» или «Нет»" };
    if (kind === "multiselect") {
        const parts = (Array.isArray(raw) ? raw : String(raw ?? "").split(/[,;]/)).map(v => String(v).trim()).filter(Boolean);
        const options = column.options ?? [];
        if (parts.some(v => !options.includes(v))) return { ok: false, error: "Выберите значения из списка" };
        const chosen = options.filter(o => parts.includes(o));
        return { ok: true, value: chosen.length ? chosen : null };
    }
    if (kind === "relation") {
        // номера записей: из окна выбора — массивом, из вставки — «3, 7»
        const parts = (Array.isArray(raw) ? raw : String(raw ?? "").split(/[,;]/)).map(v => String(v).trim()).filter(Boolean);
        if (parts.some(v => !/^[1-9]\d*$/.test(v))) return { ok: false, error: "Нужны номера записей" };
        const ids = [...new Set(parts.map(Number))];
        return { ok: true, value: ids.length ? ids : null };
    }
    const text = String(raw ?? "").trim();
    if (kind === "number") {
        if (!text) return { ok: true, value: null };
        const plain = column.format ? stripUnits(text) : text;
        const number = Number(plain.replace(/\s/g, "").replace(",", "."));
        return Number.isFinite(number) ? { ok: true, value: number } : { ok: false, error: "Нужно число" };
    }
    if (kind === "user" || kind === "id") {
        if (!text) return { ok: true, value: null };
        return /^\d+$/.test(text) && Number(text) > 0 ? { ok: true, value: Number(text) } : { ok: false, error: "Нужен номер (id) записи" };
    }
    if (kind === "datetime") {
        if (!text) return { ok: true, value: null };
        // из редактора приходит местное время, из вставки — возможно, готовое ISO
        const date = ISO_TIME.test(text) ? new Date(text) : null;
        return date && !Number.isNaN(date.getTime())
            ? { ok: true, value: date.toISOString() }
            : { ok: false, error: "Дата и время в формате ГГГГ-ММ-ДДTЧЧ:ММ" };
    }
    if (kind === "date") {
        if (!text) return { ok: true, value: null };
        return /^\d{4}-\d{2}-\d{2}$/.test(text) ? { ok: true, value: text } : { ok: false, error: "Дата в формате ГГГГ-ММ-ДД" };
    }
    if (kind === "select") {
        if (!text) return { ok: true, value: null };
        return column.options?.includes(text) ? { ok: true, value: text } : { ok: false, error: "Выберите значение из списка" };
    }
    if (kind === "text" || kind === "textarea") return { ok: true, value: text || null };
    return { ok: false, error: "Эту колонку править нельзя" };
}

/** Значение не изменилось (пусто и null — одно и то же). */
export function sameValue(a, b) {
    const empty = v => v === null || v === undefined || v === "" || (Array.isArray(v) && !v.length);
    if (empty(a) || empty(b)) return empty(a) && empty(b);
    if (typeof a === "string" && typeof b === "string" && ISO_TIME.test(a) && ISO_TIME.test(b)) {
        return toDate(a).getTime() === toDate(b).getTime();
    }
    if (Array.isArray(a) && Array.isArray(b)) return JSON.stringify(a) === JSON.stringify(b);
    return a === b;
}

/** Копия списка строк, где у строки rowId поля заменены на patch. */
export function patchRow(items, rowId, patch) {
    return items.map(row => (row._id === rowId ? { ...row, ...patch } : row));
}

/** Текст для пользователя по ошибке запроса. */
export function messageForError(error) {
    const text = error?.message;
    switch (error?.status) {
        case 409: return "Строку уже изменили — данные обновлены. Повторите правку";
        case 403: return text || "Нет прав править эту запись";
        case 404: return "Запись не найдена или удалена";
        case 422: return text || "Значение не подходит";
        default: return text || "Не удалось сохранить";
    }
}

/** После этих ошибок строку на экране нужно перечитать: она устарела или исчезла. */
export function needsReload(error) {
    return error?.status === 409 || error?.status === 404;
}

/**
 * Одна правка на сервер. `version` — _version строки на момент правки; patchCell({rowId, field, value, version})
 * возвращает ответ сервера (`{ version, row }`). Исход: сохранено (с обновлённой строкой) или ошибка с текстом.
 */
export async function saveCell({ rowId, field, value, version, patchCell }) {
    try {
        const result = await patchCell({ rowId, field, value, version });
        return { status: "saved", row: result.row, version: result.version, ...(result.warnings?.length ? { warnings: result.warnings } : {}) };
    } catch (error) {
        return { status: "error", error, message: messageForError(error), reload: needsReload(error) };
    }
}

/**
 * Очередь правок по строке: следующая правка той же строки стартует после предыдущей и с её новой версией.
 * Иначе две быстрые правки подряд ушли бы с одной версией, и вторая получила бы ложный конфликт.
 */
export function createRowQueue() {
    const tails = new Map();
    return {
        run(rowId, task) {
            const previous = tails.get(rowId) ?? Promise.resolve();
            const next = previous.catch(() => {}).then(task);
            tails.set(rowId, next);
            next.catch(() => {}).finally(() => { if (tails.get(rowId) === next) tails.delete(rowId); });
            return next;
        },
    };
}

/** Куда сместить выделение по клавише-стрелке. Из таблицы не выходит. */
export function moveSelection(selected, key, rowCount, colCount) {
    if (!selected || rowCount < 1 || colCount < 1) return selected;
    const clampRow = r => Math.max(0, Math.min(rowCount - 1, r));
    const clampCol = c => Math.max(0, Math.min(colCount - 1, c));
    switch (key) {
        case "ArrowUp": return { r: clampRow(selected.r - 1), c: selected.c };
        case "ArrowDown": return { r: clampRow(selected.r + 1), c: selected.c };
        case "ArrowLeft": return { r: selected.r, c: clampCol(selected.c - 1) };
        case "ArrowRight": return { r: selected.r, c: clampCol(selected.c + 1) };
        case "Home": return { r: selected.r, c: 0 };
        case "End": return { r: selected.r, c: colCount - 1 };
        default: return selected;
    }
}

/** Куда перейти после правки: Enter — вниз, Tab — вправо (с переносом на следующую строку), Shift+Tab — влево. */
export function selectionAfterCommit(selected, how, rowCount, colCount) {
    if (!selected) return selected;
    if (how === "enter") return moveSelection(selected, "ArrowDown", rowCount, colCount);
    if (how === "tab") {
        if (selected.c < colCount - 1) return { r: selected.r, c: selected.c + 1 };
        return selected.r < rowCount - 1 ? { r: selected.r + 1, c: 0 } : selected;
    }
    if (how === "shift-tab") {
        if (selected.c > 0) return { r: selected.r, c: selected.c - 1 };
        return selected.r > 0 ? { r: selected.r - 1, c: colCount - 1 } : selected;
    }
    return selected;
}

/** Ключ ячейки для словарей ошибок и ожидания сохранения. */
export const cellKey = (rowId, field) => `${rowId}:${field}`;
