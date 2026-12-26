// Дерево фильтров: условия и группы «все» (and) / «любое» (or). Простой случай «всё через И» остаётся плоским списком —
// так его понимают старые виды и сервер. Путь группы или условия — массив индексов от корня.

export const MAX_DEPTH = 3; // корневая группа — первый уровень
export const MAX_CONDITIONS = 20;

export const isGroup = node => Array.isArray(node?.items);
export const asGroup = spec => (Array.isArray(spec) ? { op: "and", items: spec } : spec);

/** Группа «И» без вложенных групп — это просто список. «Любое» остаётся группой, иначе выбор потеряется. */
const simplify = group => (group.op === "and" && !group.items.some(isGroup) ? group.items : group);

export function countConditions(spec) {
    return asGroup(spec).items.reduce((n, item) => n + (isGroup(item) ? countConditions(item) : 1), 0);
}

function update(group, path, change) {
    if (!path.length) return change(group);
    const [head, ...rest] = path;
    return { ...group, items: group.items.map((item, i) => (i === head ? update(item, rest, change) : item)) };
}
const edit = (spec, path, change) => simplify(update(asGroup(spec), path, change));

export const addCondition = (spec, path, condition) => edit(spec, path, g => ({ ...g, items: [...g.items, condition] }));
export const addGroup = (spec, path) =>
    edit(spec, path, g => ({ ...g, items: [...g.items, { op: g.op === "and" ? "or" : "and", items: [] }] }));
export const setGroupOp = (spec, path, op) => edit(spec, path, g => ({ ...g, op }));
export const removeNode = (spec, path) =>
    edit(spec, path.slice(0, -1), g => ({ ...g, items: g.items.filter((_, i) => i !== path[path.length - 1]) }));

const mapTree = (group, leaf) => ({
    op: group.op,
    items: group.items
        .map(item => (isGroup(item) ? mapTree(item, leaf) : leaf(item)))
        .filter(item => item && !(isGroup(item) && !item.items.length)),
});

/** То, что уходит на сервер: без пустых групп (их он не принимает); пустой фильтр — []. */
export function compactFilters(spec) {
    const group = mapTree(asGroup(spec ?? []), x => x);
    return group.items.length ? simplify(group) : [];
}

/** Для сохранённого вида и сравнения: у каждого условия есть value. */
export const normalizeFilters = spec => {
    const compact = compactFilters(spec);
    const leaf = f => ({ field: f.field, op: f.op, value: f.value ?? null });
    return Array.isArray(compact) ? compact.map(leaf) : mapTree(compact, leaf);
};

/** Убирает условия по колонкам, которых больше нет. Если убирать нечего, возвращает тот же объект. */
export function pruneFilters(spec, known, allowed = () => true) {
    const group = mapTree(asGroup(spec), f => (known.has(f.field) && allowed(f) ? f : null));
    if (countConditions(group) === countConditions(spec)) return spec;
    return compactFilters(group);
}

/** Значение параметра `filters` или null, если условий нет. */
export const filtersParam = spec => (spec && countConditions(spec) ? JSON.stringify(compactFilters(spec)) : null);
