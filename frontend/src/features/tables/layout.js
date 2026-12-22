// Чистая логика оформления таблицы: ширина колонок, закрепление первой колонки, итоги и заливка ячеек.
// Без React; хранилище браузера передаётся параметром — поэтому покрыта тестами (layout.test.js).

// ─── Раскладка (хранится в браузере по источнику) ─────────────────────────────
export const MIN_COL_WIDTH = 60;
export const MAX_COL_WIDTH = 800;
export const DEFAULT_AGGREGATE = "sum";
const LAYOUT_KEY_PREFIX = "spisoc_tables_layout:";

export const AGGREGATES = [
    { key: "sum", label: "Сумма" },
    { key: "avg", label: "Среднее" },
    { key: "min", label: "Минимум" },
    { key: "max", label: "Максимум" },
    { key: "count", label: "Количество" },
];
const AGGREGATE_KEYS = new Set(AGGREGATES.map(a => a.key));

export const emptyLayout = () => ({ widths: {}, freeze: false, aggregate: DEFAULT_AGGREGATE });

export const clampWidth = width => Math.min(MAX_COL_WIDTH, Math.max(MIN_COL_WIDTH, Math.round(Number(width) || 0)));

/** Приводит сохранённое к безопасному виду: чужой или испорченный JSON не должен ломать таблицу. */
export function normalizeLayout(raw) {
    const layout = emptyLayout();
    if (!raw || typeof raw !== "object") return layout;
    if (raw.widths && typeof raw.widths === "object" && !Array.isArray(raw.widths)) {
        for (const [key, value] of Object.entries(raw.widths)) {
            if (typeof value === "number" && Number.isFinite(value)) layout.widths[key] = clampWidth(value);
        }
    }
    layout.freeze = raw.freeze === true;
    if (AGGREGATE_KEYS.has(raw.aggregate)) layout.aggregate = raw.aggregate;
    return layout;
}

function browserStorage() {
    try {
        return globalThis.localStorage ?? null;
    } catch {
        return null; // доступ к хранилищу может быть запрещён настройками браузера
    }
}

export function loadLayout(source, storage = browserStorage()) {
    try {
        return normalizeLayout(JSON.parse(storage?.getItem(LAYOUT_KEY_PREFIX + source) ?? "null"));
    } catch {
        return emptyLayout();
    }
}

export function saveLayout(source, layout, storage = browserStorage()) {
    try {
        const isDefault = !Object.keys(layout.widths).length && !layout.freeze && layout.aggregate === DEFAULT_AGGREGATE;
        if (isDefault) storage?.removeItem(LAYOUT_KEY_PREFIX + source);
        else storage?.setItem(LAYOUT_KEY_PREFIX + source, JSON.stringify(layout));
    } catch {
        /* хранилище недоступно — оформление просто не запомнится */
    }
}

/** Ширина одной колонки; `null` возвращает колонке ширину по умолчанию. */
export function withWidth(layout, key, width) {
    const widths = { ...layout.widths };
    if (width === null || width === undefined) delete widths[key];
    else widths[key] = clampWidth(width);
    return { ...layout, widths };
}

/** Первое изменение ширины: фиксируем текущую ширину всех колонок, чтобы остальные не «прыгнули». */
export function withSnapshot(layout, snapshot) {
    if (Object.keys(layout.widths).length) return layout;
    const widths = {};
    for (const [key, width] of Object.entries(snapshot ?? {})) widths[key] = clampWidth(width);
    return { ...layout, widths };
}

/** Ширины только показанных колонок: убранная из таблицы колонка не должна занимать место в раскладке. */
export function widthsFor(layout, keys) {
    const widths = {};
    for (const key of keys) if (layout.widths[key]) widths[key] = layout.widths[key];
    return widths;
}

// ─── Итоги ────────────────────────────────────────────────────────────────────
/** Колонки, для которых считаются итоги: числа, кроме номеров и идентификаторов (сервер делает то же самое). */
export const isSummable = column => column.type === "number" && column.key !== "id" && !column.key.endsWith("_id");

export const aggregateLabel = fn => AGGREGATES.find(a => a.key === fn)?.label ?? fn;

export function formatTotal(value, fn) {
    if (value === null || value === undefined) return "—";
    return Number(value).toLocaleString("ru-RU", { maximumFractionDigits: fn === "count" ? 0 : fn === "avg" ? 2 : 4 });
}

/**
 * Текст ячейки итоговой строки. Деньги разных валют не складываются: у колонки суммы итоги идут по валютам
 * («1 200 USD · 500 EUR»), у остальных числовых колонок — одно значение. Не числовая колонка — пустая строка.
 */
export function totalCellText(column, totals, fn) {
    if (!totals || !isSummable(column)) return "";
    const byCurrency = totals.currencies?.[column.key];
    if (byCurrency) {
        const parts = byCurrency
            .filter(entry => entry[fn] !== null && entry[fn] !== undefined)
            .map(entry => (fn === "count" ? formatTotal(entry[fn], fn) : `${formatTotal(entry[fn], fn)} ${entry.currency ?? "—"}`));
        return parts.length ? parts.join(" · ") : "—";
    }
    const entry = totals.columns?.[column.key];
    return entry ? formatTotal(entry[fn], fn) : "";
}

// ─── Заливка ячеек ────────────────────────────────────────────────────────────
export const FILL_PALETTE = [
    { key: "yellow", label: "Жёлтый" },
    { key: "green", label: "Зелёный" },
    { key: "blue", label: "Голубой" },
    { key: "red", label: "Красный" },
    { key: "orange", label: "Оранжевый" },
    { key: "purple", label: "Фиолетовый" },
    { key: "gray", label: "Серый" },
];
const FILL_KEYS = new Set(FILL_PALETTE.map(p => p.key));

/** CSS-класс заливки; цвет не из списка (испорченный ответ) класса не получает. */
export const fillClass = color => (FILL_KEYS.has(color) ? `tbl-fill-${color}` : "");

/** Ячейки выделенного диапазона для запроса заливки: { row_id, field }. */
export function fillCells({ columns, items, rect }) {
    const cells = [];
    for (let r = rect.r0; r <= rect.r1; r += 1) {
        for (let c = rect.c0; c <= rect.c1; c += 1) {
            if (items[r] && columns[c]) cells.push({ row_id: items[r]._id, field: columns[c].key });
        }
    }
    return cells;
}

/** Заливка на экране после действия, не дожидаясь ответа сервера: color === null снимает заливку. */
export function applyFills(fills, cells, color) {
    const next = { ...(fills ?? {}) };
    for (const { row_id: rowId, field } of cells) {
        const key = String(rowId);
        const row = { ...(next[key] ?? {}) };
        if (color === null) delete row[field];
        else row[field] = color;
        if (Object.keys(row).length) next[key] = row;
        else delete next[key];
    }
    return next;
}
