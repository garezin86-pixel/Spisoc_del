// Чистая логика Smart Tables: запрос строк, формат значений, фильтры, сортировка, выбор колонок.
// Без React и без обращений к браузеру (хранилище передаётся параметром) — поэтому покрыта тестами (tableLogic.test.js).

import { filtersParam } from "./filterTree";

export const PAGE_SIZE = 50;
export const MAX_IN_VALUES = 100; // столько же принимает сервер в операции «одно из»

// ─── Запрос строк ─────────────────────────────────────────────────────────────
/** Query-строка для GET /tables/{source}/rows: колонки через запятую, фильтры и сортировка — JSON. */
export function buildRowsQuery({ columns, filters, sort, search, page = 1, size = PAGE_SIZE }) {
    const qs = new URLSearchParams();
    if (columns?.length) qs.set("columns", columns.join(","));
    const where = filtersParam(filters);
    if (where) qs.set("filters", where);
    if (sort?.length) qs.set("sort", JSON.stringify(sort));
    if (search?.trim()) qs.set("search", search.trim());
    qs.set("page", String(page));
    qs.set("size", String(size));
    return qs.toString();
}

/** Query-строка для GET /tables/{source}/totals: те же колонки, фильтры и поиск, что у строк (без сортировки и страниц). */
export function buildTotalsQuery({ columns, filters, search }) {
    const qs = new URLSearchParams();
    if (columns?.length) qs.set("columns", columns.join(","));
    const where = filtersParam(filters);
    if (where) qs.set("filters", where);
    if (search?.trim()) qs.set("search", search.trim());
    return qs.toString();
}

// ─── Сортировка ───────────────────────────────────────────────────────────────
export const MAX_SORTS = 3; // столько ключей сортировки принимает сервер

/**
 * Клик по заголовку: по возрастанию → по убыванию → порядок источника по умолчанию. Заменяет всю сортировку одной колонкой;
 * несколько колонок — Shift+клик (nextSortMulti) или меню колонки.
 */
export function nextSort(sort, key) {
    const direction = sortDirection(sort, key);
    if (direction === null) return [{ field: key, direction: "asc" }];
    if (direction === "asc") return [{ field: key, direction: "desc" }];
    return [];
}

/** Shift+клик: добавить колонку вторым/третьим ключом; повторно — сменить направление, затем убрать. Больше MAX_SORTS не добавляет. */
export function nextSortMulti(sort, key) {
    const list = [...(sort ?? [])];
    const i = list.findIndex(s => s.field === key);
    if (i < 0) return list.length >= MAX_SORTS ? list : [...list, { field: key, direction: "asc" }];
    if (list[i].direction === "asc") list[i] = { ...list[i], direction: "desc" };
    else list.splice(i, 1);
    return list;
}

/** Меню колонки: поставить колонку в сортировку. `add` — не трогая остальные ключи (если колонка уже есть, меняется её сторона). */
export function setSortKey(sort, key, direction, { add = false } = {}) {
    if (!add) return [{ field: key, direction }];
    const list = [...(sort ?? [])];
    const i = list.findIndex(s => s.field === key);
    if (i >= 0) list[i] = { ...list[i], direction };
    else if (list.length < MAX_SORTS) list.push({ field: key, direction });
    return list;
}

export const removeSortKey = (sort, key) => (sort ?? []).filter(s => s.field !== key);

export function sortDirection(sort, key) {
    const current = sort?.find(s => s.field === key);
    return current ? current.direction : null;
}

/** Номер колонки среди ключей сортировки (1, 2, 3) или null. */
export function sortPosition(sort, key) {
    const i = (sort ?? []).findIndex(s => s.field === key);
    return i >= 0 ? i + 1 : null;
}

// ─── Значения ─────────────────────────────────────────────────────────────────
const ID_TYPES = ["user", "client", "deal"];

function isIdColumn(column) {
    return column.key === "id" || column.key.endsWith("_id") || ID_TYPES.includes(column.type);
}

/** Значение ячейки для показа. Пусто — пустая строка (пустоту рисует компонент). */
export function formatCell(value, column, { timeZone } = {}) {
    if (value === null || value === undefined || value === "") return "";
    switch (column.type) {
        case "boolean":
            return value ? "Да" : "Нет";
        case "date": {
            const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(value));
            return m ? `${m[3]}.${m[2]}.${m[1]}` : String(value);
        }
        case "datetime": {
            const d = new Date(value);
            if (Number.isNaN(d.getTime())) return String(value);
            return d.toLocaleString("ru-RU", { dateStyle: "short", timeStyle: "short", timeZone });
        }
        case "multiselect":
            return Array.isArray(value) ? value.join(", ") : String(value);
        case "number":
            if (typeof value !== "number") return String(value);
            if (column.format === "money") {
                const amount = value.toLocaleString("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 4 });
                return column.currency ? `${amount} ${column.currency}` : amount;
            }
            if (column.format === "percent") return `${value.toLocaleString("ru-RU", { maximumFractionDigits: 4 })} %`;
            if (isIdColumn(column)) return String(value); // номера и id — без разделителей разрядов
            return value.toLocaleString("ru-RU", { maximumFractionDigits: 4 });
        default:
            return String(value);
    }
}

// ─── Фильтры ──────────────────────────────────────────────────────────────────
const OP_LABELS = {
    eq: "равно",
    ne: "не равно",
    contains: "содержит",
    gt: "больше",
    gte: "не меньше",
    lt: "меньше",
    lte: "не больше",
    starts_with: "начинается с",
    ends_with: "заканчивается на",
    between: "в периоде",
    today: "— сегодня",
    this_week: "— эта неделя",
    this_month: "— этот месяц",
    in: "одно из",
    not_in: "не из списка",
    is_null: "пусто",
    not_null: "не пусто",
};
const DATE_OP_LABELS = { eq: "в день", gt: "позже", gte: "с", lt: "раньше", lte: "по" };

export function opLabel(op, type) {
    if ((type === "date" || type === "datetime") && DATE_OP_LABELS[op]) return DATE_OP_LABELS[op];
    if (type === "multiselect" && MULTI_LABELS[op]) return MULTI_LABELS[op];
    return OP_LABELS[op] ?? op;
}

const NO_VALUE_OPS = ["is_null", "not_null", "today", "this_week", "this_month"];
export const opNeedsValue = op => !NO_VALUE_OPS.includes(op);
export const isListOp = op => op === "in" || op === "not_in";
const MULTI_LABELS = { in: "содержит любое из", not_in: "не содержит" };

/** Колонки, по которым можно фильтровать. */
export function filterableColumns(columns) {
    return columns.filter(c => c.filterable && c.ops?.length);
}

/** Операции колонки для выбора. По времени «равно» не даём: значение — дата, а совпасть с точной минутой нельзя. */
export function opsFor(column) {
    const ops = column.ops ?? [];
    return column.type === "datetime" ? ops.filter(op => op !== "eq") : ops;
}

function parseOne(column, raw) {
    switch (column.type) {
        case "number":
        case "user":
        case "client":
        case "deal": {
            const text = String(raw ?? "").trim().replace(/\s/g, "").replace(",", ".");
            const number = Number(text);
            if (!text || !Number.isFinite(number)) return { ok: false, error: "Нужно число" };
            if (ID_TYPES.includes(column.type) && !Number.isInteger(number)) return { ok: false, error: "Нужен целый номер (id)" };
            return { ok: true, value: number };
        }
        case "boolean":
            if (raw === true || raw === "true") return { ok: true, value: true };
            if (raw === false || raw === "false") return { ok: true, value: false };
            return { ok: false, error: "Выберите «Да» или «Нет»" };
        case "date":
        case "datetime":
            return /^\d{4}-\d{2}-\d{2}$/.test(String(raw ?? ""))
                ? { ok: true, value: String(raw) }
                : { ok: false, error: "Укажите дату" };
        case "select":
            return column.options?.includes(raw)
                ? { ok: true, value: raw }
                : { ok: false, error: "Выберите значение из списка" };
        default: {
            const text = String(raw ?? "").trim();
            if (!text) return { ok: false, error: "Введите значение" };
            if (text.length > 200) return { ok: false, error: "Не длиннее 200 символов" };
            return { ok: true, value: text };
        }
    }
}

/**
 * Введённое значение → значение для фильтра (то, что примет сервер) или понятная ошибка.
 * Для «пусто / не пусто» значения нет. Для «одно из» — массив или строка через запятую.
 */
export function parseFilterValue(column, op, raw) {
    if (!opNeedsValue(op)) return { ok: true, value: undefined };
    if (op === "between") {
        const [from, to] = Array.isArray(raw) ? raw : [];
        const first = parseOne(column, from);
        const last = parseOne(column, to);
        if (!first.ok || !last.ok) return { ok: false, error: "Укажите обе даты" };
        if (first.value > last.value) return { ok: false, error: "Начало периода позже конца" };
        return { ok: true, value: [first.value, last.value] };
    }
    if (isListOp(op)) {
        const parts = Array.isArray(raw) ? raw : String(raw ?? "").split(",").map(s => s.trim()).filter(Boolean);
        if (!parts.length) return { ok: false, error: "Укажите хотя бы одно значение" };
        if (parts.length > MAX_IN_VALUES) return { ok: false, error: `Не больше ${MAX_IN_VALUES} значений` };
        const values = [];
        for (const part of parts) {
            const parsed = parseOne(column, part);
            if (!parsed.ok) return parsed;
            values.push(parsed.value);
        }
        return { ok: true, value: values };
    }
    return parseOne(column, raw);
}

/** Условие фильтра в виде, который уходит на сервер: без поля value для «пусто / не пусто». */
export function makeFilter(column, op, value) {
    return opNeedsValue(op) ? { field: column.key, op, value } : { field: column.key, op };
}

/** Подпись условия для чипа: «Сумма не меньше 100». */
export function describeFilter(filter, columns) {
    const column = columns.find(c => c.key === filter.field);
    const label = column?.label ?? filter.field;
    const op = opLabel(filter.op, column?.type);
    if (!opNeedsValue(filter.op)) return `${label} ${op}`;
    const show = v => (column ? formatCell(v, column) || String(v) : String(v));
    const value = Array.isArray(filter.value) ? filter.value.map(show).join(filter.op === "between" ? " — " : ", ") : show(filter.value);
    return `${label} ${op} ${value}`;
}

// ─── Выбор и порядок колонок ──────────────────────────────────────────────────
const COLUMNS_KEY_PREFIX = "spisoc_tables_cols_";
const SOURCE_KEY = "spisoc_tables_source";
const FALLBACK_COLUMNS = 6;

function browserStorage() {
    try {
        return globalThis.localStorage ?? null;
    } catch {
        return null; // доступ к хранилищу может быть запрещён настройками браузера
    }
}

export function loadColumnPrefs(source, storage = browserStorage()) {
    try {
        const parsed = JSON.parse(storage?.getItem(COLUMNS_KEY_PREFIX + source) ?? "null");
        return Array.isArray(parsed) ? parsed.filter(k => typeof k === "string") : null;
    } catch {
        return null;
    }
}

export function saveColumnPrefs(source, keys, storage = browserStorage()) {
    try {
        if (keys) storage?.setItem(COLUMNS_KEY_PREFIX + source, JSON.stringify(keys));
        else storage?.removeItem(COLUMNS_KEY_PREFIX + source);
    } catch {
        /* хранилище недоступно — настройки просто не запомнятся */
    }
}

export function loadLastSource(storage = browserStorage()) {
    try {
        return storage?.getItem(SOURCE_KEY) ?? null;
    } catch {
        return null;
    }
}

export function saveLastSource(source, storage = browserStorage()) {
    try {
        storage?.setItem(SOURCE_KEY, source);
    } catch {
        /* не запомнится */
    }
}

/**
 * Какие колонки показывать и в каком порядке: сохранённый выбор, из которого убраны исчезнувшие колонки
 * (например, удалённое свое поле); если пусто — набор источника по умолчанию; в крайнем случае первые колонки.
 */
export function visibleColumnKeys(meta, saved) {
    const known = new Set(meta.columns.map(c => c.key));
    const keep = list => (list ?? []).filter((k, i, all) => known.has(k) && all.indexOf(k) === i);
    const fromSaved = keep(saved);
    if (fromSaved.length) return fromSaved;
    const fromDefault = keep(meta.default_columns);
    if (fromDefault.length) return fromDefault;
    return meta.columns.slice(0, FALLBACK_COLUMNS).map(c => c.key);
}

/** Объекты колонок в порядке показа. */
export function columnsByKeys(meta, keys) {
    const byKey = new Map(meta.columns.map(c => [c.key, c]));
    return keys.map(k => byKey.get(k)).filter(Boolean);
}

/** Показать или скрыть колонку. Последнюю видимую скрыть нельзя: пустая таблица бесполезна. */
export function toggleColumn(keys, key) {
    if (keys.includes(key)) return keys.length > 1 ? keys.filter(k => k !== key) : keys;
    return [...keys, key];
}

/** Сдвинуть видимую колонку на `delta` позиций (−1 влево, +1 вправо). */
/** Перетаскивание: колонка `from` встаёт на место колонки `to` (остальные сдвигаются). Неизвестные ключи ничего не меняют. */
export function reorderColumn(keys, from, to) {
    const a = keys.indexOf(from);
    const b = keys.indexOf(to);
    if (a < 0 || b < 0 || a === b) return keys;
    const next = [...keys];
    next.splice(b, 0, next.splice(a, 1)[0]);
    return next;
}

export function moveColumn(keys, key, delta) {
    const from = keys.indexOf(key);
    const to = from + delta;
    if (from < 0 || to < 0 || to >= keys.length) return keys;
    const next = [...keys];
    next.splice(to, 0, next.splice(from, 1)[0]);
    return next;
}
