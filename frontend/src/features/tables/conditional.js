// Условное форматирование: правила «если значение в колонке такое, закрасить ячейку». Чистая логика без React.
// Правило: { id, column, op, value, value2, color }. Для колонки действует первое подходящее правило (порядок важен).
// Заливка, поставленная вручную (fills), всегда сильнее правила. Правила хранятся в браузере по источнику.
import { FILL_PALETTE } from "./layout";

export const MAX_RULES = 20;
const KEY_PREFIX = "spisoc_tables_rules:";
const COLORS = new Set(FILL_PALETTE.map(p => p.key));
const hasStyle = r => COLORS.has(r.color) || COLORS.has(r.textColor) || r.bold === true;

const EMPTY_OPS = [{ key: "empty", label: "пусто" }, { key: "notempty", label: "не пусто" }];
const OPS_BY_TYPE = {
    number: [
        { key: "gt", label: "больше", input: "number" }, { key: "gte", label: "не меньше", input: "number" },
        { key: "lt", label: "меньше", input: "number" }, { key: "lte", label: "не больше", input: "number" },
        { key: "eq", label: "равно", input: "number" }, { key: "ne", label: "не равно", input: "number" },
        { key: "between", label: "между", input: "number", second: true }, ...EMPTY_OPS,
    ],
    text: [
        { key: "contains", label: "содержит", input: "text" }, { key: "eq", label: "равно", input: "text" },
        { key: "ne", label: "не равно", input: "text" }, ...EMPTY_OPS,
    ],
    select: [{ key: "eq", label: "равно", input: "option" }, { key: "ne", label: "не равно", input: "option" }, ...EMPTY_OPS],
    boolean: [{ key: "yes", label: "Да" }, { key: "no", label: "Нет" }],
    date: [
        { key: "overdue", label: "раньше сегодняшнего дня (просрочено)" }, { key: "today", label: "сегодня" },
        { key: "within", label: "в ближайшие N дней (с сегодня)", input: "number" },
        { key: "before", label: "раньше даты", input: "date" }, { key: "after", label: "позже даты", input: "date" }, ...EMPTY_OPS,
    ],
    link: EMPTY_OPS, // пользователь, клиент, сделка: в строке лежит номер, сравнивать нечего, кроме «задано / не задано»
};
OPS_BY_TYPE.datetime = OPS_BY_TYPE.date;
const opsKey = type => (OPS_BY_TYPE[type] ? type : "link");

/** Операции, доступные для колонки этого типа. */
export const opsFor = type => OPS_BY_TYPE[opsKey(type)];
export const findOp = (type, op) => opsFor(type).find(o => o.key === op) ?? null;

const isBlank = v => v === null || v === undefined || v === "" || (Array.isArray(v) && !v.length);

/** Номер дня по календарю (для сравнения дат без часов). `date` — ГГГГ-ММ-ДД, `datetime` — момент в местном времени. */
export function dayNumber(value) {
    if (isBlank(value)) return null;
    const text = String(value);
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text);
    if (m) return Math.floor(Date.UTC(+m[1], +m[2] - 1, +m[3]) / 86400000);
    const d = new Date(text);
    if (Number.isNaN(d.getTime())) return null;
    return Math.floor(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()) / 86400000);
}
export const todayNumber = (now = new Date()) => Math.floor(Date.UTC(now.getFullYear(), now.getMonth(), now.getDate()) / 86400000);

const toNumber = v => {
    if (isBlank(v) || typeof v === "boolean") return null;
    const n = typeof v === "number" ? v : Number(String(v).replace(",", "."));
    return Number.isFinite(n) ? n : null;
};

/** Подходит ли значение под правило. Пустое значение подходит только правилам «пусто». */
export function matches(rule, value, column, today = todayNumber()) {
    const blank = isBlank(value);
    if (rule.op === "empty") return blank;
    if (rule.op === "notempty") return !blank;
    if (rule.op === "yes") return value === true;
    if (rule.op === "no") return value === false;
    if (blank) return false;
    switch (column.type) {
        case "number": {
            const n = toNumber(value);
            const a = toNumber(rule.value);
            if (n === null || a === null) return false;
            switch (rule.op) {
                case "gt": return n > a;
                case "gte": return n >= a;
                case "lt": return n < a;
                case "lte": return n <= a;
                case "eq": return n === a;
                case "ne": return n !== a;
                case "between": { const b = toNumber(rule.value2); return b !== null && n >= Math.min(a, b) && n <= Math.max(a, b); }
                default: return false;
            }
        }
        case "date":
        case "datetime": {
            const day = dayNumber(value);
            if (day === null) return false;
            switch (rule.op) {
                case "overdue": return day < today;
                case "today": return day === today;
                case "within": { const n = toNumber(rule.value); return n !== null && day >= today && day <= today + n; }
                case "before": { const d = dayNumber(rule.value); return d !== null && day < d; }
                case "after": { const d = dayNumber(rule.value); return d !== null && day > d; }
                default: return false;
            }
        }
        default: {
            const a = String(value).toLowerCase();
            const b = String(rule.value ?? "").toLowerCase();
            if (rule.op === "contains") return b !== "" && a.includes(b);
            if (rule.op === "eq") return a === b;
            if (rule.op === "ne") return a !== b;
            return false;
        }
    }
}

/** Правила по колонкам для быстрого поиска при отрисовке: { ключ колонки: [правила по порядку] }. */
export function groupRules(rules) {
    const map = {};
    for (const rule of rules ?? []) (map[rule.column] ??= []).push(rule);
    return map;
}

/** Цвет ячейки по правилам колонки (первое подходящее) или null. */
export function conditionalColor(columnRules, value, column, today) {
    if (!columnRules?.length) return null;
    for (const rule of columnRules) if (matches(rule, value, column, today)) return rule.color;
    return null;
}

/** Оформление ячеек по правилам: { color, textColor, bold }. Для колонки действует первое подходящее правило
 *  «ячейка», для строки — первое подходящее «вся строка»; свойства ячейки сильнее свойств строки. */
export function rowStyler(rules, columns, today) {
    const byKey = new Map(columns.map(c => [c.key, c]));
    const cellRules = groupRules((rules ?? []).filter(r => r.target !== "row"));
    const rowRules = (rules ?? []).filter(r => r.target === "row");
    return row => {
        // правило по скрытой колонке для строки не действует: её значения в выборке нет
        const whole = rowRules.find(r => byKey.has(r.column) && matches(r, row[r.column], byKey.get(r.column), today));
        return column => {
            const own = cellRules[column.key]?.find(r => matches(r, row[column.key], column, today));
            return {
                color: own?.color ?? whole?.color ?? null,
                textColor: own?.textColor ?? whole?.textColor ?? null,
                bold: Boolean(own?.bold || whole?.bold),
            };
        };
    };
}

/** Сколько строк страницы подходит под правило и у скольких из них фон закрыт ручной заливкой. null — колонки нет. */
export function ruleCoverage(rule, columns, items, fills, today) {
    const column = columns.find(c => c.key === rule.column);
    if (!column) return null;
    const found = items.filter(row => matches(rule, row[rule.column], column, today));
    const painted = rule.color ? found.filter(row => fills?.[String(row._id)]?.[rule.column]).length : 0;
    return { found: found.length, painted };
}

/** Проверка правила из формы. Возвращает { ok: true, rule } или { ok: false, error }. */
export function normalizeRule(raw, columns) {
    const column = columns.find(c => c.key === raw?.column);
    if (!column) return { ok: false, error: "Выберите колонку" };
    const op = findOp(column.type, raw.op);
    if (!op) return { ok: false, error: "Это условие не подходит к колонке" };
    if ((raw.color && !COLORS.has(raw.color)) || (raw.textColor && !COLORS.has(raw.textColor)) || !hasStyle(raw)) {
        return { ok: false, error: "Выберите цвет" };
    }
    const rule = { id: String(raw.id ?? `r${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`), column: column.key, op: op.key };
    if (raw.color) rule.color = raw.color;
    if (raw.textColor) rule.textColor = raw.textColor;
    if (raw.bold) rule.bold = true;
    if (raw.target === "row") rule.target = "row";
    if (op.input === "number") {
        if (toNumber(raw.value) === null) return { ok: false, error: "Введите число" };
        rule.value = toNumber(raw.value);
        if (op.second) {
            if (toNumber(raw.value2) === null) return { ok: false, error: "Введите второе число" };
            rule.value2 = toNumber(raw.value2);
        }
        if (op.key === "within" && rule.value < 0) return { ok: false, error: "Число дней не может быть отрицательным" };
    } else if (op.input === "date") {
        if (dayNumber(raw.value) === null || !/^\d{4}-\d{2}-\d{2}$/.test(String(raw.value))) return { ok: false, error: "Выберите дату" };
        rule.value = String(raw.value);
    } else if (op.input === "text" || op.input === "option") {
        const text = String(raw.value ?? "").trim();
        if (!text) return { ok: false, error: "Введите значение" };
        rule.value = text.slice(0, 100);
    }
    return { ok: true, rule };
}

/** Понятная запись правила: «Сумма: больше 1000 → Красный». */
export function describeRule(rule, columns) {
    const column = columns.find(c => c.key === rule.column);
    const label = column?.label ?? rule.column;
    const op = column ? findOp(column.type, rule.op) : null;
    const name = key => (FILL_PALETTE.find(p => p.key === key)?.label ?? key).toLowerCase();
    const style = [
        rule.color && name(rule.color), rule.textColor && `${name(rule.textColor)} текст`, rule.bold && "жирный",
        rule.target === "row" && "вся строка",
    ].filter(Boolean).join(", ");
    let cond = op?.label ?? rule.op;
    if (rule.op === "between") cond = `между ${rule.value} и ${rule.value2}`;
    else if (rule.op === "within") cond = `в ближайшие ${rule.value} дн.`;
    else if (rule.op === "before" || rule.op === "after") cond = `${op.label.replace("даты", "")}${String(rule.value).split("-").reverse().join(".")}`;
    else if (rule.value !== undefined) cond = `${cond} ${rule.value}`;
    return `${label}: ${cond} → ${style}`;
}

// ─── Хранение в браузере ──────────────────────────────────────────────────────
function browserStorage() {
    try {
        return globalThis.localStorage ?? null;
    } catch {
        return null;
    }
}

/** Правила источника из браузера; испорченные записи (и правила для колонок, которых нет) отбрасываются. */
export function loadRules(source, storage = browserStorage()) {
    try {
        const raw = JSON.parse(storage?.getItem(KEY_PREFIX + source) ?? "[]");
        if (!Array.isArray(raw)) return [];
        return raw
            .filter(r => r && typeof r.column === "string" && typeof r.op === "string" && hasStyle(r))
            .slice(0, MAX_RULES);
    } catch {
        return [];
    }
}

export function saveRules(source, rules, storage = browserStorage()) {
    try {
        if (!rules.length) storage?.removeItem(KEY_PREFIX + source);
        else storage?.setItem(KEY_PREFIX + source, JSON.stringify(rules.slice(0, MAX_RULES)));
    } catch {
        /* хранилище недоступно — правила просто не запомнятся */
    }
}
