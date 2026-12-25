// Выбор уровней группировки и подписи агрегатов. Сами группы и числа считает сервер.

export const MAX_LEVELS = 3;
export const BUCKETS = { day: "по дням", month: "по месяцам", year: "по годам" };
export const AGGREGATES = { sum: "Сумма", avg: "Среднее", min: "Минимум", max: "Максимум", count: "Заполнено" };

const ALWAYS = ["select", "boolean", "date", "datetime"];
export const isDateColumn = column => column?.type === "date" || column?.type === "datetime";
export const groupableColumns = columns => columns.filter(c => c.groupable || ALWAYS.includes(c.type));

/** [{key, bucket}] → значение параметра group_by. Пустые и повторные уровни пропускаются. */
export function groupByParam(levels, columns) {
    const seen = new Set();
    const parts = [];
    for (const { key, bucket } of levels) {
        const column = columns.find(c => c.key === key);
        if (!column || seen.has(key)) continue;
        seen.add(key);
        parts.push(isDateColumn(column) ? `${key}:${bucket || "month"}` : key);
    }
    return parts.join(",");
}

const format = value => (value === null || value === undefined ? "—" : value.toLocaleString("ru-RU", { maximumFractionDigits: 2 }));

/** Строки «колонка: значение» для группы; суммы разных валют идут отдельно и не складываются. */
export function aggregateTexts(group, fn, columns) {
    const label = key => columns.find(c => c.key === key)?.label ?? key;
    const plain = Object.entries(group.columns ?? {}).map(([key, agg]) => `${label(key)}: ${format(agg[fn])}`);
    const money = Object.entries(group.currencies ?? {}).flatMap(([key, list]) =>
        list.map(agg => `${label(key)}: ${format(agg[fn])}${fn === "count" ? "" : ` ${agg.currency ?? "без валюты"}`}`),
    );
    return [...plain, ...money];
}
