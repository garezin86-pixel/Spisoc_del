// История действий над таблицей: отмена (Ctrl+Z) и повтор (Ctrl+Y). Чистая логика без React — покрыта history.test.js.
//
// Запись истории — одно действие пользователя:
//   { kind: "rows", op: "add" | "delete", label, rowIds: [id] }               добавление или удаление строки своей таблицы
//   { kind: "cells", label, changes: [{ rowId, field, before, after }] }   правка ячейки, вставка, очистка, заполнение вниз
//   { kind: "fills", label, changes: [{ rowId, field, before, after }] }   заливка; значение — цвет или null (без заливки)
// Отмена возвращает `before`, повтор — `after`. Запись попадает в историю только после того, как сервер принял действие.
import { applyFills } from "./layout";

export const HISTORY_LIMIT = 100;

export const emptyHistory = () => ({ past: [], future: [] });
export const canUndo = history => history.past.length > 0;
export const canRedo = history => history.future.length > 0;

/** Новое действие пользователя: дальше можно отменять, а «повторить» после нового действия уже не имеет смысла. */
export function record(history, entry, limit = HISTORY_LIMIT) {
    if (entry?.kind === "rows") {
        return entry.rowIds?.length ? { past: [...history.past, entry].slice(-limit), future: [] } : history;
    }
    if (!entry?.changes?.length) return history;
    const changes = entry.changes.filter(c => !sameValue(c.before, c.after));
    if (!changes.length) return history; // ничего не изменилось — отменять нечего
    return { past: [...history.past, { ...entry, changes }].slice(-limit), future: [] };
}

/** Запись, которую заденет отмена или повтор; null — стек пуст. */
export function peek(history, direction) {
    const stack = direction === "undo" ? history.past : history.future;
    return stack[stack.length - 1] ?? null;
}

/** Действие применено на сервере: запись переходит из одного стека в другой. */
export function commit(history, direction) {
    const entry = peek(history, direction);
    if (!entry) return history;
    if (direction === "undo") return { past: history.past.slice(0, -1), future: [...history.future, entry] };
    return { past: [...history.past, entry].slice(-HISTORY_LIMIT), future: history.future.slice(0, -1) };
}

const sameValue = (a, b) => (a ?? null) === (b ?? null);
const valueFor = (change, direction) => (direction === "undo" ? change.before : change.after) ?? null;

/** Подпись для подсказки на кнопке: «Отменить: вставка (12 ячеек)». */
export function describeEntry(entry) {
    if (!entry) return "";
    if (entry.kind === "rows") return entry.rowIds.length > 1 ? `${entry.label} (строк: ${entry.rowIds.length})` : entry.label;
    const n = entry.changes.length;
    return n > 1 ? `${entry.label} (ячеек: ${n})` : entry.label;
}

/**
 * Что сделать с строками записи `rows`: отмена добавления и повтор удаления удаляют строки, отмена удаления и повтор
 * добавления — возвращают их (строка удаляется мягко, поэтому у неё прежний номер и значения).
 */
export const rowsAction = (entry, direction) => ((entry.op === "add") === (direction === "undo") ? "delete" : "restore");

/**
 * Тело запроса вставки для отмены/повтора записи `cells`: строки по одной с нужными значениями.
 * `versionOf(rowId)` — известная версия строки (или null): сервер откажет, если строку успели изменить.
 */
export function cellsPayload(entry, direction, versionOf = () => null) {
    const rows = new Map();
    for (const change of entry.changes) {
        if (!rows.has(change.rowId)) rows.set(change.rowId, { row_id: change.rowId, version: versionOf(change.rowId) ?? null, values: {} });
        rows.get(change.rowId).values[change.field] = valueFor(change, direction);
    }
    return [...rows.values()];
}

/** Тело запроса заливки для отмены/повтора записи `fills`. */
export function fillsPayload(entry, direction) {
    return entry.changes.map(change => ({ row_id: change.rowId, field: change.field, color: valueFor(change, direction) }));
}

/** Заливка на экране после отмены/повтора записи `fills`, не дожидаясь перечитывания страницы. */
export function fillsAfter(fills, entry, direction) {
    let next = fills ?? {};
    for (const change of entry.changes) {
        next = applyFills(next, [{ row_id: change.rowId, field: change.field }], valueFor(change, direction));
    }
    return next;
}

/** Запись `cells` для вставки, очистки и заполнения вниз: прежние значения берутся из строк на экране в момент действия. */
export function pasteEntry(plan, items, label = "вставка") {
    const byId = new Map(items.map(row => [row._id, row]));
    const changes = [];
    for (const row of plan.rows) {
        for (const [field, after] of Object.entries(row.values)) {
            changes.push({ rowId: row.row_id, field, before: byId.get(row.row_id)?.[field] ?? null, after });
        }
    }
    return { kind: "cells", label, changes };
}
