// Вставка диапазона и массовые правки в таблице (этап 10): прямоугольник выделения, раскладка значений из буфера по
// колонкам и строкам, разбор значений по типам колонок, ошибки по ячейкам. Без React и без браузера — покрыто тестами
// (paste.test.js). Запись делает сервер одной транзакцией (`POST /tables/{source}/paste`), здесь — подготовка.
import { cellKey, editorKind, parseCellInput, sameValue } from "./cellEdit";

export const MAX_PASTE_ROWS = 500; // как на сервере
export const MAX_PASTE_CELLS = 5000;
export const MAX_ERRORS_SHOWN = 50;

const TRUE_WORDS = new Set(["да", "true", "1", "yes", "y", "+", "истина", "✓"]);
const FALSE_WORDS = new Set(["нет", "false", "0", "no", "n", "-", "ложь"]);

/** Прямоугольник между якорем и концом выделения (границы включительно). */
export function selectionRect(anchor, extent) {
    const end = extent ?? anchor;
    return {
        r0: Math.min(anchor.r, end.r), r1: Math.max(anchor.r, end.r),
        c0: Math.min(anchor.c, end.c), c1: Math.max(anchor.c, end.c),
    };
}

export const rectCells = rect => (rect.r1 - rect.r0 + 1) * (rect.c1 - rect.c0 + 1);
export const inRect = (rect, r, c) => r >= rect.r0 && r <= rect.r1 && c >= rect.c0 && c <= rect.c1;

/** Дата из Excel (ДД.ММ.ГГГГ) → ГГГГ-ММ-ДД; ГГГГ-ММ-ДД остаётся как есть; несуществующая дата — как есть (ошибку даст разбор). */
export function normalizeDate(text) {
    const match = /^(\d{1,2})\.(\d{1,2})\.(\d{4})$/.exec(text.trim());
    if (!match) return text;
    const [, d, m, y] = match;
    const iso = `${y}-${m.padStart(2, "0")}-${d.padStart(2, "0")}`;
    const parsed = new Date(`${iso}T00:00:00Z`);
    return Number.isNaN(parsed.getTime()) || parsed.toISOString().slice(0, 10) !== iso ? text : iso;
}

/**
 * Текст ячейки из буфера → значение для колонки: { ok, value } или { ok: false, error }; { skip: true } — пустой флажок
 * не меняется. Флажок понимает «Да/Нет», true/false, 1/0; дату — и по-русски (ДД.ММ.ГГГГ).
 */
export function parsePasted(column, text) {
    const kind = editorKind(column);
    const trimmed = String(text ?? "").trim();
    if (kind === "boolean") {
        if (trimmed === "") return { skip: true };
        const word = trimmed.toLowerCase();
        if (TRUE_WORDS.has(word)) return { ok: true, value: true };
        if (FALSE_WORDS.has(word)) return { ok: true, value: false };
        return { ok: false, error: "Нужно «Да» или «Нет»" };
    }
    return parseCellInput(column, kind === "date" ? normalizeDate(trimmed) : trimmed);
}

/**
 * План вставки: что отправить на сервер и что не получилось подготовить.
 *  · значения раскладываются от левого верхнего угла выделения вправо и вниз;
 *  · одна ячейка буфера при выделении большего диапазона заполняет весь диапазон (массовая правка);
 *  · колонки только для чтения пропускаются (их названия — в `readOnly`), строки и колонки за пределами таблицы — в
 *    `skippedRows` и `skippedCols`, ячейки, где значение не меняется, — в `unchanged`;
 *  · значение, которое не подходит колонке, — в `errors` (тогда на сервер ничего не уходит).
 * Результат: { rows: [{ row_id, version, values }], cells, errors, readOnly, skippedRows, skippedCols, unchanged, single }.
 * `single` — вставка одной ячейки в одну: { r, c, raw } для обычной правки без окна подтверждения.
 */
export function planPaste({ columns, items, rect, matrix, isEditable }) {
    const plan = { rows: [], cells: 0, errors: [], readOnly: [], skippedRows: 0, skippedCols: 0, unchanged: 0, single: null };
    if (!matrix.length || !matrix[0]) return plan;
    const fill = matrix.length === 1 && matrix[0].length === 1 && rectCells(rect) > 1;
    const height = fill ? rect.r1 - rect.r0 + 1 : matrix.length;
    const width = fill ? rect.c1 - rect.c0 + 1 : Math.max(...matrix.map(r => r.length));
    plan.skippedRows = Math.max(0, rect.r0 + height - items.length);
    plan.skippedCols = Math.max(0, rect.c0 + width - columns.length);
    const readOnly = new Set();

    for (let i = 0; i < height && rect.r0 + i < items.length; i += 1) {
        const row = items[rect.r0 + i];
        const values = {};
        for (let j = 0; j < width && rect.c0 + j < columns.length; j += 1) {
            const column = columns[rect.c0 + j];
            if (!isEditable(column)) { readOnly.add(column.label); continue; }
            const text = fill ? matrix[0][0] : (matrix[i][j] ?? "");
            const parsed = parsePasted(column, text);
            if (parsed.skip) continue;
            if (!parsed.ok) {
                plan.errors.push({ row_id: row._id, field: column.key, message: parsed.error });
                continue;
            }
            if (sameValue(parsed.value, row[column.key])) { plan.unchanged += 1; continue; }
            values[column.key] = parsed.value;
            plan.cells += 1;
        }
        if (Object.keys(values).length) plan.rows.push({ row_id: row._id, version: row._version ?? null, values });
    }
    plan.readOnly = [...readOnly];
    if (plan.rows.length === 1 && plan.cells === 1 && height === 1 && width === 1) {
        const [only] = plan.rows;
        const column = columns[rect.c0];
        const value = only.values[column.key];
        plan.single = { r: rect.r0, c: rect.c0, raw: typeof value === "boolean" ? value : (matrix[0][0] ?? "") };
    }
    return plan;
}

/** Слишком большая вставка: возвращает пояснение или null (сервер принимает до 500 строк и 5000 ячеек). */
export function planLimitError(plan) {
    if (plan.rows.length > MAX_PASTE_ROWS) return `Не больше ${MAX_PASTE_ROWS} строк за одну вставку, а здесь ${plan.rows.length}`;
    if (plan.cells > MAX_PASTE_CELLS) return `Не больше ${MAX_PASTE_CELLS} ячеек за одну вставку, а здесь ${plan.cells}`;
    return null;
}

/** Ошибки (локальные и от сервера) по ячейкам для подсветки в таблице: ключ строка:колонка → сообщение. */
export function errorsByCell(errors) {
    const map = {};
    for (const e of errors) if (!(cellKey(e.row_id, e.field) in map)) map[cellKey(e.row_id, e.field)] = e.message;
    return map;
}

/** Строка ошибки для списка в окне: «Строка 12 · Сумма: Нужно число». */
export function describeError(error, columns) {
    const label = columns.find(c => c.key === error.field)?.label ?? error.field;
    return `Строка ${error.row_id} · ${label}: ${error.message}`;
}

/** Значения диапазона как строки для буфера: пусто — «», флажок — Да/Нет, остальное как есть (id связей, даты ГГГГ-ММ-ДД). */
export function rangeToMatrix({ columns, items, rect }) {
    const matrix = [];
    for (let r = rect.r0; r <= rect.r1 && r < items.length; r += 1) {
        const line = [];
        for (let c = rect.c0; c <= rect.c1 && c < columns.length; c += 1) {
            const value = items[r][columns[c].key];
            line.push(value === null || value === undefined ? "" : typeof value === "boolean" ? (value ? "Да" : "Нет") : String(value));
        }
        matrix.push(line);
    }
    return matrix;
}

/** Диапазон для очистки: пустая строка в каждой ячейке (флажки не очищаются: пустой флажок при вставке не меняется). */
export const clearMatrix = rect => Array.from({ length: rect.r1 - rect.r0 + 1 }, () => Array.from({ length: rect.c1 - rect.c0 + 1 }, () => ""));

/** Заполнение вниз (как Ctrl+D в Excel): значения первой строки диапазона повторяются во всех его строках. */
export function fillDownMatrix({ columns, items, rect }) {
    const [first] = rangeToMatrix({ columns, items, rect: { ...rect, r1: rect.r0 } });
    return Array.from({ length: rect.r1 - rect.r0 + 1 }, () => [...first]);
}

/** Сообщение после вставки: что записано и что не поместилось. */
export function pasteSummary(plan, result) {
    const parts = [`Записано ячеек: ${result.cells}, строк: ${result.rows}`];
    if (plan.unchanged) parts.push(`без изменений: ${plan.unchanged}`);
    if (plan.skippedRows) parts.push(`не поместилось строк: ${plan.skippedRows}`);
    if (plan.skippedCols) parts.push(`не поместилось колонок: ${plan.skippedCols}`);
    if (plan.readOnly.length) parts.push(`только для чтения, пропущены: ${plan.readOnly.join(", ")}`);
    return `${parts.join("; ")}.`;
}
