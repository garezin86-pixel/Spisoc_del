// Итоговая строка: функция для каждой числовой колонки отдельно (сумма, среднее, минимум, максимум, количество).
// Колонка без своей функции берёт общую (layout.aggregate). Хранится в браузере по источнику, рядом с раскладкой.
import { AGGREGATES } from "./layout";

const KEY_PREFIX = "spisoc_tables_aggs:";
const FUNCTIONS = new Set(AGGREGATES.map(a => a.key));

function browserStorage() {
    try {
        return globalThis.localStorage ?? null;
    } catch {
        return null;
    }
}

/** Функции по колонкам: { ключ колонки: "sum" | "avg" | … }. Испорченные записи отбрасываются. */
export function loadColumnAggregates(source, storage = browserStorage()) {
    try {
        const raw = JSON.parse(storage?.getItem(KEY_PREFIX + source) ?? "{}");
        if (!raw || typeof raw !== "object" || Array.isArray(raw)) return {};
        return Object.fromEntries(Object.entries(raw).filter(([key, fn]) => key && FUNCTIONS.has(fn)));
    } catch {
        return {};
    }
}

export function saveColumnAggregates(source, aggregates, storage = browserStorage()) {
    try {
        if (!Object.keys(aggregates).length) storage?.removeItem(KEY_PREFIX + source);
        else storage?.setItem(KEY_PREFIX + source, JSON.stringify(aggregates));
    } catch {
        /* хранилище недоступно — выбор просто не запомнится */
    }
}

/** Функция итога колонки: своя, если выбрана, иначе общая. */
export const aggregateFor = (aggregates, key, fallback) => (FUNCTIONS.has(aggregates?.[key]) ? aggregates[key] : fallback);

/** Новый набор: `fn` совпала с общей — запись не нужна (колонка «как у всех»); null — тоже сбрасывает. */
export function withColumnAggregate(aggregates, key, fn, fallback) {
    const next = { ...aggregates };
    if (!FUNCTIONS.has(fn) || fn === fallback) delete next[key];
    else next[key] = fn;
    return next;
}
