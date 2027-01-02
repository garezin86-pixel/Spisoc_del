import { filtersParam } from "./filterTree";
import { apiRequest, downloadFile } from "../../api";
import { buildRowsQuery, buildTotalsQuery } from "./tableLogic";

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
export function getRows(token, source, { columns, filters, sort, search, page, size }) {
    const query = buildRowsQuery({ columns, filters, sort, search, page, size });
    return apiRequest({ path: `/tables/${encodeURIComponent(source)}/rows?${query}`, token });
}

/** Итоги числовых колонок по ВСЕМ строкам под условиями (не только по странице): { rows, columns, currencies }. */
export function getTotals(token, source, { columns, filters, search }) {
    const query = buildTotalsQuery({ columns, filters, search });
    return apiRequest({ path: `/tables/${encodeURIComponent(source)}/totals?${query}`, token });
}

/** Заливка ячеек: `cells` — [{ row_id, field, color }], color null снимает заливку. Ответ: { source, cells }. */
export function setFills(token, source, cells) {
    return apiRequest({ path: `/tables/${encodeURIComponent(source)}/fills`, method: "PUT", token, body: { cells } });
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

// ─── Свои таблицы: создание, структура, участники, строки, импорт (этап 7.5) ───
const userTablePath = (id, tail = "") => `/user-custom-tables/${id}${tail}`;

/** Создать таблицу `{ name, description?, visibility, columns: [{ name, data_type, options? }] }`. */
export function createUserTable(token, body) {
    return apiRequest({ path: "/user-custom-tables", method: "POST", token, body });
}

/** Название, описание, иконка, видимость, owner_id (последнее — только admin и manager). */
export function updateUserTable(token, tableId, body) {
    return apiRequest({ path: userTablePath(tableId), method: "PATCH", token, body });
}

export function deleteUserTable(token, tableId) {
    return apiRequest({ path: userTablePath(tableId), method: "DELETE", token });
}

export function addUserColumn(token, tableId, body) {
    return apiRequest({ path: userTablePath(tableId, "/columns"), method: "POST", token, body });
}

/** Название, значения списка (`options`) или порядок (`position`). Тип и ключ не меняются. */
export function updateUserColumn(token, tableId, columnId, body) {
    return apiRequest({ path: userTablePath(tableId, `/columns/${columnId}`), method: "PATCH", token, body });
}

export function deleteUserColumn(token, tableId, columnId) {
    return apiRequest({ path: userTablePath(tableId, `/columns/${columnId}`), method: "DELETE", token });
}

/** Участники ограниченной таблицы: [{ user_id, username, can_edit }]. */
export function getMembers(token, tableId) {
    return apiRequest({ path: userTablePath(tableId, "/members"), token });
}

/** Заменяет список участников целиком: `{ members: [{ user_id, can_edit }] }`. */
export function setMembers(token, tableId, members) {
    return apiRequest({ path: userTablePath(tableId, "/members"), method: "PUT", token, body: { members } });
}

/** Новая строка; пустые `values` — пустая строка таблицы. */
export function addUserRow(token, tableId, values = {}) {
    return apiRequest({ path: userTablePath(tableId, "/rows"), method: "POST", token, body: { values } });
}

export function deleteUserRow(token, tableId, rowId) {
    return apiRequest({ path: userTablePath(tableId, `/rows/${rowId}`), method: "DELETE", token });
}

/** История изменений ячейки: { supported, reason, items: [{ at, user_name, action, old, new, old_label, new_label }], truncated }. */
export function getCellHistory(token, source, rowId, field, limit = 50) {
    const params = new URLSearchParams({ field, limit: String(limit) });
    return apiRequest({ path: `/tables/${encodeURIComponent(source)}/${rowId}/history?${params}`, token });
}

/** Вернуть удалённую строку (отмена удаления, повтор добавления); строка, которая уже на месте, возвращается как есть. */
export function restoreUserRow(token, tableId, rowId) {
    return apiRequest({ path: userTablePath(tableId, `/rows/${rowId}/restore`), method: "POST", token });
}

const fileForm = (file, fields = {}) => {
    const form = new FormData();
    form.append("file", file);
    for (const [key, value] of Object.entries(fields)) form.append(key, String(value));
    return form;
};

/** Колонки файла (примеры значений и подсказанный тип) для создания таблицы из файла. */
export function fromFileColumns(token, file) {
    return apiRequest({ path: "/user-custom-tables/from-file/columns", method: "POST", token, body: fileForm(file) });
}

/** Создать таблицу из файла. `columns` — JSON-строка выбранных колонок; `dryRun` — только отчёт. */
export function createFromFile(token, file, { name, visibility, columns, dryRun }) {
    const fields = { name, visibility, dry_run: dryRun };
    if (columns) fields.columns = columns;
    return apiRequest({ path: "/user-custom-tables/from-file", method: "POST", token, body: fileForm(file, fields) });
}

/** Колонки файла и колонки таблицы с подсказанным сопоставлением. */
export function importColumns(token, tableId, file) {
    return apiRequest({ path: userTablePath(tableId, "/import/columns"), method: "POST", token, body: fileForm(file) });
}

/** Импорт строк в таблицу. `mapping` — JSON-строка `{ "c12": 0 }`; `dryRun` — только отчёт. */
export function importRows(token, tableId, file, { mapping, dryRun }) {
    return apiRequest({ path: userTablePath(tableId, "/import"), method: "POST", token, body: fileForm(file, { mapping, dry_run: dryRun }) });
}

// ─── Оборудование сделки и свои поля (этап 7.6) ───
export function listDealItems(token, dealId) {
    return apiRequest({ path: `/deals/${dealId}/items`, token });
}

/** Новая позиция `{ name, price }`; цена — в валюте сделки, можно null. */
export function addDealItem(token, dealId, body) {
    return apiRequest({ path: `/deals/${dealId}/items`, method: "POST", token, body });
}

/** Только изменённые поля; `price: null` очищает цену. */
export function updateDealItem(token, dealId, itemId, body) {
    return apiRequest({ path: `/deals/${dealId}/items/${itemId}`, method: "PATCH", token, body });
}

export function deleteDealItem(token, dealId, itemId) {
    return apiRequest({ path: `/deals/${dealId}/items/${itemId}`, method: "DELETE", token });
}

/** Подсказка ранее введённых названий оборудования (частые сверху, до 10). */
export function suggestItemNames(token, q) {
    return apiRequest({ path: `/deal-items/suggest?q=${encodeURIComponent(q)}`, token });
}

/** Свои поля клиентов (`client`) или сделок (`deal`). */
export function listCustomFields(token, entityType) {
    return apiRequest({ path: `/custom-fields?entity_type=${encodeURIComponent(entityType)}`, token });
}

/** `{ entity_type, name, field_type, options? }` — admin и manager. */
export function createCustomField(token, body) {
    return apiRequest({ path: "/custom-fields", method: "POST", token, body });
}

/** Название, `options` (только список) или `position`. Тип не меняется. */
export function updateCustomField(token, fieldId, body) {
    return apiRequest({ path: `/custom-fields/${fieldId}`, method: "PATCH", token, body });
}

export function deleteCustomField(token, fieldId) {
    return apiRequest({ path: `/custom-fields/${fieldId}`, method: "DELETE", token });
}

// ─── Сохранённые виды (этап 8) ───
/** Готовые, общие и личные виды; `source` — виды одной таблицы. */
export function listViews(token, source) {
    const query = source ? `?source=${encodeURIComponent(source)}` : "";
    return apiRequest({ path: `/table-views${query}`, token });
}

/** `{ name, source, visibility, columns, filters, sort }`; общие виды создают только admin и manager. */
export function createView(token, body) {
    return apiRequest({ path: "/table-views", method: "POST", token, body });
}

/** Название, видимость, колонки, фильтры, сортировка — только переданное. Источник не меняется. */
export function updateView(token, viewId, body) {
    return apiRequest({ path: `/table-views/${viewId}`, method: "PATCH", token, body });
}

export function deleteView(token, viewId) {
    return apiRequest({ path: `/table-views/${viewId}`, method: "DELETE", token });
}

// ─── Сводка и выгрузка (этап 9) ───
/** Сводка: группы по колонке `groupBy` с количеством и суммами отдельно по валютам; `filters` — как у строк. */
export function getReport(token, source, { groupBy, filters }) {
    const params = new URLSearchParams({ group_by: groupBy });
    const where = filtersParam(filters);
    if (where) params.set("filters", where);
    return apiRequest({ path: `/tables/${encodeURIComponent(source)}/report?${params}`, token });
}

// ─── Вставка диапазона и массовые правки (этап 10) ───
/**
 * Применить значения многих ячеек одной транзакцией: все или ни одной. `rows` — [{ row_id, version, values }];
 * `dryRun` — только проверить. Ответ 200 с ошибками по ячейкам (`errors`), а не HTTP-ошибка: см. PasteResult.
 */
export function pasteCells(token, source, { rows, dryRun }) {
    return apiRequest({
        path: `/tables/${encodeURIComponent(source)}/paste`, method: "POST", token, body: { rows, dry_run: Boolean(dryRun) },
    });
}

/** Группы строк с одинаковыми значениями в колонках `keys`. */
export function findDuplicates(token, tableId, keys) {
    const params = new URLSearchParams({ columns: keys.join(",") });
    return apiRequest({ path: `/user-custom-tables/${tableId}/duplicates?${params}`, token });
}

/** Общие правила условного форматирования: { source, can_edit, rules }. */
export function getSharedRules(token, source) {
    return apiRequest({ path: `/tables/${encodeURIComponent(source)}/rules`, token });
}

export function setSharedRules(token, source, rules) {
    return apiRequest({ path: `/tables/${encodeURIComponent(source)}/rules`, method: "PUT", token, body: { rules } });
}

/** Копия строки своей таблицы; `values` заменяют скопированные значения. */
export function duplicateUserRow(token, tableId, rowId, values = {}) {
    return apiRequest({ path: `/user-custom-tables/${tableId}/rows/${rowId}/duplicate`, method: "POST", token, body: { values } });
}

/** Группы одного уровня внутри `path` (ключи родительских групп). */
export function getGroups(token, source, { groupBy, path = [], columns, filters, search, page = 1 }) {
    const params = new URLSearchParams({ group_by: groupBy, path: JSON.stringify(path), page: String(page) });
    if (columns?.length) params.set("columns", columns.join(","));
    const where = filtersParam(filters);
    if (where) params.set("filters", where);
    if (search) params.set("search", search);
    return apiRequest({ path: `/tables/${encodeURIComponent(source)}/groups?${params}`, token });
}

/** Строки одной группы (страницами). */
export function getGroupRows(token, source, { groupBy, path, columns, filters, sort, search, page = 1, size = 50 }) {
    const params = new URLSearchParams(buildRowsQuery({ columns, filters, sort, search, page, size }));
    params.set("group_by", groupBy);
    params.set("group_path", JSON.stringify(path));
    return apiRequest({ path: `/tables/${encodeURIComponent(source)}/rows?${params}`, token });
}

/** Стартовый вид источника; key = null — без него. */
export function setDefaultView(token, source, key) {
    return apiRequest({ path: "/table-views/default", method: "PUT", token, body: { source, key } });
}

/** Смена типа колонки: при dry_run только отчёт. */
export function convertUserColumn(token, tableId, columnId, body) {
    return apiRequest({ path: `/user-custom-tables/${tableId}/columns/${columnId}/convert`, method: "POST", token, body });
}

// ─── Управление своими таблицами ─────────────────────────────────────────────
const UCT = "/user-custom-tables";
const post = (token, path, body) => apiRequest({ path: `${UCT}${path}`, method: "POST", token, body });

export const listAllUserTables = token => apiRequest({ path: UCT, token });
export const listTemplates = token => apiRequest({ path: `${UCT}/templates`, token });
export const createFromTemplate = (token, body) => post(token, "/from-template", body);
export const createFromSelection = (token, body) => post(token, "/from-selection", body);
export const copyUserTable = (token, tableId, body) => post(token, `/${tableId}/copy`, body);
export const setTableArchived = (token, tableId, archived) => post(token, `/${tableId}/${archived ? "archive" : "unarchive"}`);
export const getTableJournal = (token, tableId) => apiRequest({ path: `${UCT}/${tableId}/journal`, token });

// ─── Связи между своими таблицами ────────────────────────────────────────────
export function getRelationOptions(token, tableId, columnId, search = "") {
    const query = search ? `?${new URLSearchParams({ search })}` : "";
    return apiRequest({ path: `/user-custom-tables/${tableId}/columns/${columnId}/options${query}`, token });
}

export function getRowLinks(token, tableId, rowId) {
    return apiRequest({ path: `/user-custom-tables/${tableId}/rows/${rowId}/links`, token });
}

// ─── Совместная работа ───────────────────────────────────────────────────────
export const getTableGroups = (token, tableId) => apiRequest({ path: `/user-custom-tables/${tableId}/groups`, token });
export const setTableGroups = (token, tableId, groups) =>
    apiRequest({ path: `/user-custom-tables/${tableId}/groups`, method: "PUT", token, body: { groups } });
export const listCompanyGroups = token => apiRequest({ path: "/groups?page=1&size=100", token });

const rowPath = (tableId, rowId, suffix) => `/user-custom-tables/${tableId}/rows/${rowId}${suffix}`;
export const getDiscussion = (token, tableId, rowId) => apiRequest({ path: rowPath(tableId, rowId, "/discussion"), token });
export const addRowComment = (token, tableId, rowId, text) =>
    apiRequest({ path: rowPath(tableId, rowId, "/comments"), method: "POST", token, body: { text } });
export const deleteRowItem = (token, tableId, rowId, kind, id) =>
    apiRequest({ path: rowPath(tableId, rowId, `/${kind}/${id}`), method: "DELETE", token });
export const uploadRowFile = (token, tableId, rowId, file) => {
    const form = new FormData();
    form.append("file", file);
    return apiRequest({ path: rowPath(tableId, rowId, "/files"), method: "POST", token, body: form });
};
export const downloadRowFile = (token, tableId, rowId, file) =>
    downloadFile({ path: rowPath(tableId, rowId, `/files/${file.id}`), token, fallbackName: file.filename });
