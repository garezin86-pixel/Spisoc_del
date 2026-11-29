import { apiRequest } from "../../api";
import { buildRowsQuery } from "./tableLogic";

// Слой API Smart Tables: только запросы, без состояния. Формат ответов описан в docs/smart-tables.md.

/** Источники таблиц: клиенты, сделки, оборудование и самостоятельные таблицы (`uct_<id>`), которые видит пользователь. */
export function listSources(token) {
    return apiRequest({ path: "/tables", token });
}

/** Колонки источника: тип, операции фильтра, значения списков, флаги editable / linked. */
export function getMeta(token, source) {
    return apiRequest({ path: `/tables/${encodeURIComponent(source)}/meta`, token });
}

/** Страница строк. `columns` — ключи через запятую, `filters` и `sort` уходят JSON-строками. */
export function getRows(token, source, { columns, filters, sort, page, size }) {
    const query = buildRowsQuery({ columns, filters, sort, page, size });
    return apiRequest({ path: `/tables/${encodeURIComponent(source)}/rows?${query}`, token });
}

/** Правка одной ячейки. `version` — _version строки; при расхождении сервер отвечает 409. Ответ: { version, row }. */
export function patchCell(token, source, { rowId, field, value, version }) {
    const body = { field, value };
    if (version) body.version = version;
    return apiRequest({ path: `/tables/${encodeURIComponent(source)}/${rowId}/cells`, method: "PATCH", token, body });
}

/** Самостоятельная таблица: права текущего пользователя (can_edit_rows, can_manage) и колонки. */
export function getUserTable(token, tableId) {
    return apiRequest({ path: `/user-custom-tables/${tableId}`, token });
}
