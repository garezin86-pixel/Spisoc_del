// Список своих таблиц слева: поиск по названию, папки и личный порядок (хранится в этом браузере).

const KEY = "spisoc_tables_order";

export function loadOrder(storage = globalThis.localStorage) {
    try {
        const value = JSON.parse(storage?.getItem(KEY) ?? "[]");
        return Array.isArray(value) ? value.filter(v => typeof v === "string") : [];
    } catch {
        return [];
    }
}

export function saveOrder(order, storage = globalThis.localStorage) {
    try {
        storage?.setItem(KEY, JSON.stringify(order.slice(0, 500)));
    } catch {
        /* не запомнится */
    }
}

/** Таблицы в личном порядке; новые (которых в нём нет) — в конце, как пришли с сервера. */
export function sortByOrder(items, order) {
    const place = new Map(order.map((key, i) => [key, i]));
    return [...items].sort((a, b) => (place.get(a.key) ?? order.length) - (place.get(b.key) ?? order.length));
}

/** [{ folder, items }]: сначала без папки, дальше папки по алфавиту. Поиск смотрит и на название папки. */
export function groupTables(items, order, query = "") {
    const needle = query.trim().toLowerCase();
    const groups = new Map();
    for (const item of sortByOrder(items, order)) {
        const folder = item.folder ?? "";
        if (needle && !`${item.label} ${folder}`.toLowerCase().includes(needle)) continue;
        if (!groups.has(folder)) groups.set(folder, []);
        groups.get(folder).push(item);
    }
    return [...groups].sort(([a], [b]) => a.localeCompare(b, "ru")).map(([folder, list]) => ({ folder, items: list }));
}

/** Новый порядок после перемещения таблицы на шаг внутри её папки. */
export function moveTable(items, order, key, delta) {
    const sorted = sortByOrder(items, order);
    const current = sorted.find(i => i.key === key);
    const siblings = sorted.filter(i => (i.folder ?? "") === (current?.folder ?? ""));
    const other = siblings[siblings.indexOf(current) + delta];
    const keys = sorted.map(i => i.key);
    if (!current || !other) return keys;
    const a = keys.indexOf(current.key);
    const b = keys.indexOf(other.key);
    [keys[a], keys[b]] = [keys[b], keys[a]];
    return keys;
}
