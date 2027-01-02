// Свои таблицы в интерфейсе (этап 7.5): колонки при создании, сопоставление колонок при импорте, участники,
// права на кнопки. Без React и без браузера — покрыто тестами (userTables.test.js).

import { ALL_FUNCTIONS } from "./formulaHelp";
import { LENGTH_TYPES, NUMERIC_TYPES, OPTION_TYPES } from "./columnKinds";

export const MAX_COLUMNS = 50; // как MAX_COLUMNS_PER_TABLE на сервере
export const MAX_MEMBERS = 100; // как MAX_TABLE_MEMBERS на сервере
export const MAX_IMPORT_BYTES = 5 * 1024 * 1024; // как у импорта клиентов
export const NO_COLUMN = ""; // «не импортировать» в списках сопоставления

export const VISIBILITY = [
    { value: "shared", label: "Общая — вся компания" },
    { value: "private", label: "Личная — владелец, admin и manager" },
    { value: "restricted", label: "Ограниченная — выбранные участники" },
];

/** Типы колонок, которые можно выбрать вручную. Связи с CRM тоже (client, deal, user). */
export const COLUMN_TYPES = [
    { value: "text", label: "Текст" },
    { value: "number", label: "Число" },
    { value: "date", label: "Дата" },
    { value: "boolean", label: "Флажок" },
    { value: "select", label: "Список" },
    { value: "client", label: "Клиент (связь)" },
    { value: "deal", label: "Сделка (связь)" },
    { value: "user", label: "Пользователь (связь)" },
    { value: "long_text", label: "Длинный текст" },
    { value: "money", label: "Деньги" },
    { value: "percent", label: "Процент" },
    { value: "datetime", label: "Дата и время" },
    { value: "multiselect", label: "Множественный выбор" },
    { value: "email", label: "Email" },
    { value: "phone", label: "Телефон" },
    { value: "url", label: "Ссылка" },
];

/**
 * Вычисляемая колонка: значение считается по формуле из числовых колонок строки. Добавляется только в уже созданную
 * таблицу (формула ссылается на колонки по названиям, а при создании их ещё нет) и не заполняется из файла.
 */
export const FORMULA_TYPE = { value: "formula", label: "Формула (вычисляется)" };
export const COLUMN_TYPES_WITH_FORMULA = [...COLUMN_TYPES, FORMULA_TYPE];
export const MAX_FORMULA_LENGTH = 500; // как на сервере

/** Типы, которые можно получить из файла (связи из файла не заполняются). */
export const FILE_COLUMN_TYPES = COLUMN_TYPES.filter(t => ["text", "number", "date", "boolean", "select"].includes(t.value));

const LINK_LABELS = { relation: "Связь", lookup: "Из связанной записи" };
export const typeLabel = value => COLUMN_TYPES_WITH_FORMULA.find(t => t.value === value)?.label ?? LINK_LABELS[value] ?? value;

/** Значения списка из текста: по одному в строке или через запятую / точку с запятой; без пустых и повторов. */
export function parseOptions(text) {
    const seen = new Set();
    const result = [];
    for (const part of String(text ?? "").split(/[\n,;]/)) {
        const value = part.trim();
        if (value && !seen.has(value.toLowerCase())) {
            seen.add(value.toLowerCase());
            result.push(value);
        }
    }
    return result;
}

export const optionsText = options => (options ?? []).join("\n");

/** Черновик колонки в форме создания. */
export const newColumnDraft = (extra = {}) => ({ name: "", data_type: "text", optionsText: "", formula: "", ...extra });

/**
 * Проверка колонок до отправки: понятная причина вместо 422. Возвращает текст ошибки или null.
 * Сервер всё равно проверяет сам; здесь — чтобы человек сразу видел, что поправить.
 */
export function validateColumns(drafts) {
    if (drafts.length > MAX_COLUMNS) return `Колонок не больше ${MAX_COLUMNS}`;
    const seen = new Set();
    for (const [i, draft] of drafts.entries()) {
        const name = draft.name.trim();
        if (!name) return `У колонки ${i + 1} нет названия`;
        if (name.length > 100) return `Название колонки «${name.slice(0, 20)}…» длиннее 100 символов`;
        if (seen.has(name.toLowerCase())) return `Колонка «${name}» повторяется`;
        seen.add(name.toLowerCase());
        if (OPTION_TYPES.includes(draft.data_type) && parseOptions(draft.optionsText).length === 0) return `У списка «${name}» нет значений`;
        if (draft.data_type === "formula") {
            const formula = String(draft.formula ?? "").trim();
            if (!formula) return `У формулы «${name}» нет выражения`;
            if (formula.length > MAX_FORMULA_LENGTH) return `Формула «${name}» длиннее ${MAX_FORMULA_LENGTH} символов`;
        }
    }
    return null;
}

/** Колонки для POST /user-custom-tables: пустые названия отброшены, options только у списков. */
export function columnsPayload(drafts) {
    return drafts.map(d => {
        const column = { name: d.name.trim(), data_type: d.data_type };
        if (OPTION_TYPES.includes(d.data_type)) column.options = parseOptions(d.optionsText);
        if (d.data_type === "money") column.currency = d.currency || "UAH";
        if (d.data_type === "formula") column.formula = String(d.formula ?? "").trim();
        return column;
    });
}

/** Подсказка по записи формулы: показывается под полем ввода. */
export const FORMULA_HINT = "Названия колонок — в фигурных скобках, текст — в кавычках: IF({Долг} > 0; \"должен\"; \"ок\"). "
    + "Результат — число, текст или дата; {Срок} - TODAY() — это дни. Пустая ячейка или деление на ноль дают пустой результат (CONCAT пустое пропускает).";

/** Что подсказать по концу формулы: внутри «{…» — колонки, внутри слова — функции; в кавычках — ничего. */
export function formulaSuggestions(formula, columns) {
    const text = String(formula ?? "");
    if ((text.split('"').length - 1) % 2) return [];
    const open = text.match(/\{([^{}]*)$/);
    if (open) {
        const typed = open[1].toLowerCase();
        return referencableColumns(columns)
            .filter(c => c.name.toLowerCase().includes(typed))
            .map(c => ({ label: c.name, value: `${text.slice(0, open.index)}{${c.name}}` }));
    }
    const word = text.match(/(^|[^A-Za-zА-Яа-яЁё_}])([A-Za-zА-Яа-яЁё]+)$/);
    if (!word) return [];
    const typed = word[2].toUpperCase();
    const head = text.slice(0, -typed.length);
    // по-русски набирают — по-русски и подставляется
    return ALL_FUNCTIONS.map(f => (/^[A-Z]/.test(typed) ? f.name : f.ru))
        .filter(name => name.startsWith(typed))
        .map(name => ({ label: name, value: `${head}${name}(` }));
}

/** Вставка по клику: название числовой колонки в скобках; пробел добавляется, кроме начала и места сразу после «(». */
export const insertColumnRef = (formula, name) => `${formula}${formula && !/[\s(]$/.test(formula) ? " " : ""}{${name}}`;
const REFERENCABLE = ["number", "money", "percent", "text", "long_text", "email", "phone", "url", "select", "date", "datetime", "boolean", "formula"];
export const referencableColumns = columns => (columns ?? []).filter(c => REFERENCABLE.includes(c.data_type) && c.name && !/[{}]/.test(c.name));

/** Название таблицы: обрезаем пробелы, пустое и слишком длинное — ошибка. */
export function validateTableName(name) {
    const text = String(name ?? "").trim();
    if (!text) return "Введите название таблицы";
    if (text.length > 100) return "Название не длиннее 100 символов";
    return null;
}

/** Файл можно отправлять: .csv или .xlsx, не пустой, не больше 5 МБ. Ошибка или null. */
export function validateImportFile(file) {
    if (!file) return "Выберите файл";
    if (!/\.(csv|xlsx)$/i.test(file.name ?? "")) return "Нужен файл .csv или .xlsx";
    if (file.size === 0) return "Файл пустой";
    if (file.size > MAX_IMPORT_BYTES) return "Файл больше 5 МБ";
    return null;
}

// ─── Создание таблицы из файла ──────────────────────────────────────────────────

/** Черновики колонок из ответа `/from-file/columns`: все колонки файла выбраны, тип — подсказанный сервером. */
export function draftsFromFile(fileColumns) {
    return fileColumns.map(c => ({
        index: c.index, include: true, name: c.header, data_type: c.suggested_type ?? "text", optionsText: "",
        header: c.header, samples: c.samples ?? [],
    }));
}

/** Колонки для поля `columns` запроса from-file: только выбранные, с названием и типом. */
export function fileSpecsPayload(drafts) {
    return drafts.filter(d => d.include).map(d => {
        const spec = { index: d.index, name: d.name.trim(), data_type: d.data_type };
        if (d.data_type === "select") spec.options = parseOptions(d.optionsText);
        return spec;
    });
}

/** Ошибка выбора колонок файла или null. */
export function validateFileSpecs(drafts) {
    const chosen = drafts.filter(d => d.include);
    if (!chosen.length) return "Выберите хотя бы одну колонку";
    return validateColumns(chosen);
}

// ─── Импорт в существующую таблицу ──────────────────────────────────────────────

/** Начальное сопоставление: подсказка сервера `{ "c12": 0 }` → `{ c12: "0" }` (значения select — строки). */
export function initialMapping(suggested) {
    return Object.fromEntries(Object.entries(suggested ?? {}).map(([key, index]) => [key, String(index)]));
}

/** Сопоставление для запроса: без «не импортировать», номера — числами. */
export function mappingPayload(mapping) {
    const chosen = {};
    for (const [key, index] of Object.entries(mapping)) {
        if (index !== NO_COLUMN && index !== undefined) chosen[key] = Number(index);
    }
    return chosen;
}

/** Ошибка сопоставления или null: хотя бы одна колонка, и одна колонка файла не идёт в две колонки таблицы. */
export function validateMapping(mapping) {
    const chosen = Object.entries(mappingPayload(mapping));
    if (!chosen.length) return "Сопоставьте хотя бы одну колонку";
    const used = new Set();
    for (const [, index] of chosen) {
        if (used.has(index)) return "Одна колонка файла выбрана для двух колонок таблицы";
        used.add(index);
    }
    return null;
}

/** Кому из колонок файла уже занята другой колонкой таблицы (чтобы пометить в списке). */
export function usedFileColumn(mapping, exceptKey, index) {
    return Object.entries(mapping).some(([key, value]) => key !== exceptKey && value === String(index));
}

/** Сколько строк реально появится: при предпросмотре — `to_create`, после импорта — `created`. */
export const reportCount = report => (report.dry_run ? report.to_create : report.created);

// ─── Права и участники ──────────────────────────────────────────────────────────

/** Какие кнопки показывать. Сервер проверяет права сам; это только чтобы не предлагать невозможное. */
export function tableActions(table) {
    const canEdit = table?.can_edit_rows !== false;
    const canManage = table?.can_manage === true;
    return { addRow: canEdit, importRows: canEdit, deleteRows: canEdit, settings: canManage };
}

/** Участники для PUT: без повторов, право правки — булево. */
export function membersPayload(members) {
    const seen = new Set();
    const result = [];
    for (const m of members) {
        if (seen.has(m.user_id)) continue;
        seen.add(m.user_id);
        result.push({ user_id: m.user_id, can_edit: m.can_edit !== false });
    }
    return result;
}

/** Пользователи, которых ещё можно добавить в участники (владельца добавлять незачем). */
export function addableUsers(users, members, ownerId) {
    const taken = new Set(members.map(m => m.user_id));
    return users.filter(u => !taken.has(u.id) && u.id !== ownerId);
}

/** Страница, на которой окажется новая строка при сортировке «по порядку добавления». */
export function lastPageAfterAdd(total, pageSize) {
    return Math.max(1, Math.ceil((total + 1) / pageSize));
}

/**
 * Сдвиг колонки на delta мест. Сервер хранит только число `position` (без пересчёта соседей, с дырами после удаления
 * колонок), поэтому порядок нормализуется до 0..n-1, и возвращаются PATCH-запросы `{ id, position }` для всех колонок,
 * чей номер изменился. null — двигать некуда (край списка или колонки нет).
 */
export function moveColumnRequests(columns, columnId, delta) {
    const sorted = [...columns].sort((a, b) => a.position - b.position || a.id - b.id);
    const from = sorted.findIndex(c => c.id === columnId);
    const to = from + delta;
    if (from < 0 || to < 0 || to >= sorted.length) return null;
    const [moved] = sorted.splice(from, 1);
    sorted.splice(to, 0, moved);
    return sorted.flatMap((c, index) => (c.position === index ? [] : [{ id: c.id, position: index }]));
}

// ─── Проверка данных колонки: запрет повторов и диапазон ──────────────────────
export const UNIQUE_TYPES = ["text", "number", "date", "select", "client", "deal", "user", "money", "percent", "datetime", "email", "phone", "url"];
export const REQUIRED_TYPES = [...UNIQUE_TYPES, "long_text", "multiselect", "relation"];

export const rulesDraft = column => ({
    unique: Boolean(column.is_unique),
    min: column.min_value ?? "",
    max: column.max_value ?? "",
    required: Boolean(column.is_required),
    defaultValue: column.default_value ?? "",
    description: column.description ?? "",
    maxLength: column.max_length ?? "",
    checkMode: column.check_mode ?? "block",
    locked: Boolean(column.is_locked),
});

export const DEFAULT_TYPES = ["text", "number", "date", "select", "boolean", "long_text", "money", "percent", "email", "phone", "url"];

const toNumber = raw => {
    const text = String(raw).replace(/\s/g, "").replace(",", ".");
    return text === "" ? null : Number(text);
};

/** Что отправить в PATCH по черновику правил: { patch } или { error }. Пустое поле убирает настройку (null).
 *  Поля, которых в черновике нет, не трогаются. */
export function rulesPatch(column, draft) {
    const patch = {};
    const set = (field, value, current) => { if (value !== current) patch[field] = value; };
    set("is_unique", draft.unique, Boolean(column.is_unique));
    if (NUMERIC_TYPES.includes(column.data_type)) {
        const bounds = {};
        for (const [field, raw] of [["min_value", draft.min], ["max_value", draft.max]]) {
            const value = toNumber(raw);
            if (value !== null && !Number.isFinite(value)) return { error: "Граница диапазона должна быть числом" };
            bounds[field] = value;
            set(field, value, column[field] ?? null);
        }
        if (bounds.min_value !== null && bounds.max_value !== null && bounds.min_value > bounds.max_value) {
            return { error: "Минимум больше максимума" };
        }
    }
    if (draft.locked !== undefined) set("is_locked", draft.locked, Boolean(column.is_locked));
    if (draft.required !== undefined) set("is_required", draft.required, Boolean(column.is_required));
    if (draft.description !== undefined) set("description", draft.description.trim() || null, column.description ?? null);
    if (draft.checkMode !== undefined) set("check_mode", draft.checkMode, column.check_mode ?? "block");
    if (draft.defaultValue !== undefined) {
        let value = String(draft.defaultValue).trim();
        if (NUMERIC_TYPES.includes(column.data_type)) value = value.replace(/\s/g, "").replace(",", ".");
        set("default_value", value || null, column.default_value ?? null);
    }
    if (LENGTH_TYPES.includes(column.data_type) && draft.maxLength !== undefined) {
        const value = toNumber(draft.maxLength);
        const limit = column.data_type === "long_text" ? 10000 : 2000;
        if (value !== null && !(Number.isInteger(value) && value >= 1 && value <= limit)) return { error: `Длина — целое от 1 до ${limit}` };
        set("max_length", value, column.max_length ?? null);
    }
    return { patch };
}

// ─── Новая строка и копия строки при обязательных колонках ────────────────────
const isFilledByUser = c => c.is_required && c.data_type !== "formula";

/** Что спросить перед «+ строка»: обязательные колонки без значения по умолчанию. */
export const fieldsForNewRow = columns => columns.filter(c => isFilledByUser(c) && (c.default_value ?? null) === null);

/** Что спросить перед копией: обязательные с запретом повторов — их значения не копируются. */
export const fieldsForCopy = columns => columns.filter(c => isFilledByUser(c) && c.is_unique);

/** Черновик формы → values запроса: { values } или { error } с названием незаполненной колонки. */
export function rowValues(fields, draft) {
    const values = {};
    for (const column of fields) {
        if (column.data_type === "multiselect") {
            const chosen = draft[column.key] ?? [];
            if (!chosen.length) return { error: `Заполните «${column.name}»` };
            values[column.key] = chosen;
            continue;
        }
        let value = String(draft[column.key] ?? "").trim();
        if (!value) return { error: `Заполните «${column.name}»` };
        if (NUMERIC_TYPES.includes(column.data_type)) value = value.replace(/\s/g, "").replace(",", ".");
        if (column.data_type === "datetime") value = new Date(value).toISOString();
        values[column.key] = value;
    }
    return { values };
}
