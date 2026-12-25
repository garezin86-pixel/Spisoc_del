// Сохранённые виды таблиц (этап 8): применение вида к таблице, сравнение с текущими настройками, группы для списка,
// проверка названия. Без React и без браузера — покрыто тестами (views.test.js).
import { countConditions, normalizeFilters } from "./filterTree";
import { plural } from "../../constants/crm";
import { pruneToMeta } from "./liveSync";
import { visibleColumnKeys } from "./tableLogic";

export const NO_VIEW = ""; // «Без вида» в списке

/** Название вида: не пустое, не длиннее 100 символов. Возвращает очищенное название или ошибку. */
export function parseViewName(text) {
    const name = String(text ?? "").trim();
    if (!name) return { ok: false, error: "Введите название вида" };
    if (name.length > 100) return { ok: false, error: "Название не длиннее 100 символов" };
    return { ok: true, value: name };
}

/** Текущие настройки таблицы в виде, который принимает сервер. */
export function definitionOf({ keys, filters, sort, layout }) {
    return {
        ...(layout ? { layout } : {}),
        columns: [...keys],
        filters: normalizeFilters(filters),
        sort: sort.map(s => ({ field: s.field, direction: s.direction })),
    };
}

/**
 * Что получится, если открыть вид в таблице с такими колонками (`/meta`): колонки, фильтры и сортировка без того, чего
 * в таблице больше нет (поле удалили, колонку убрали). Пустой список колонок вида — колонки таблицы по умолчанию.
 * `dropped` — сколько убрано, чтобы сказать об этом человеку.
 */
export function applyViewToMeta(view, meta) {
    const known = new Set(meta.columns.map(c => c.key));
    const wanted = view.columns.length ? [...new Set(view.columns)] : visibleColumnKeys(meta, null);
    const fallback = visibleColumnKeys(meta, null);
    const pruned = pruneToMeta(meta, { keys: wanted, filters: view.filters, sort: view.sort }, fallback);
    return {
        keys: pruned.keys,
        filters: normalizeFilters(pruned.filters),
        sort: pruned.sort,
        dropped: {
            columns: view.columns.length ? wanted.filter(k => !known.has(k)).length : 0,
            filters: countConditions(view.filters) - countConditions(pruned.filters),
            sort: view.sort.length - pruned.sort.length,
        },
    };
}

/** Фраза о том, что в виде убрано (или null, если всё на месте). */
export function droppedNotice({ columns, filters, sort }) {
    const parts = [];
    if (columns) parts.push(`${columns} ${plural(columns, "колонка", "колонки", "колонок")}`);
    if (filters) parts.push(`${filters} ${plural(filters, "условие", "условия", "условий")}`);
    if (sort) parts.push(`${sort} ${plural(sort, "ключ сортировки", "ключа сортировки", "ключей сортировки")}`);
    return parts.length ? `В виде убрано то, чего больше нет в таблице: ${parts.join(", ")}.` : null;
}

/** Равны ли настройки (колонки по порядку, фильтры и сортировка по порядку). */
export function sameDefinition(a, b) {
    return JSON.stringify(definitionOf({ keys: a.columns, filters: a.filters, sort: a.sort }))
        === JSON.stringify(definitionOf({ keys: b.columns, filters: b.filters, sort: b.sort }));
}

/** Изменили ли настройки с тех пор, как открыли вид (сравнивается с тем, что реально применилось к таблице). */
export function isDirty(view, meta, state) {
    const applied = applyViewToMeta(view, meta);
    return !sameDefinition(
        { columns: applied.keys, filters: applied.filters, sort: applied.sort },
        { columns: state.keys, filters: state.filters, sort: state.sort },
    );
}

/** Группы для списка: готовые, общие, мои. */
export function groupViews(views) {
    return {
        builtin: views.filter(v => v.builtin),
        shared: views.filter(v => !v.builtin && v.visibility === "shared"),
        mine: views.filter(v => !v.builtin && v.visibility === "private"),
    };
}

/** Вид можно обновить или удалить: сохранённый и доступный пользователю для правки. */
export const isEditableView = view => Boolean(view) && !view.builtin && view.can_edit === true;

/** Кратко, что сохранится в виде: «Колонок: 6, условий: 1, сортировка по 2 ключам». */
export function definitionSummary({ columns, filters, sort }) {
    const parts = [`колонок: ${columns.length}`, `условий: ${countConditions(filters)}`];
    parts.push(sort.length ? `сортировка по ${sort.length} ${plural(sort.length, "ключу", "ключам", "ключам")}` : "без сортировки");
    const text = parts.join(", ");
    return text.charAt(0).toUpperCase() + text.slice(1);
}

export const emptyGrouping = () => ({ levels: [], fn: "sum" });

/** Оформление экрана в том виде, в каком его хранит вид. Настройки убранных колонок не сохраняются. */
export function viewLayout({ keys, layout, columnAggs, mode, grouping }) {
    const shown = map => Object.fromEntries(keys.filter(k => map[k] !== undefined).map(k => [k, map[k]]));
    return {
        widths: shown(layout.widths),
        freeze: layout.freeze,
        aggregate: layout.aggregate,
        column_aggregates: shown(columnAggs),
        mode: mode === "groups" ? "groups" : "table",
        group_by: grouping.levels.map(l => ({ key: l.key, bucket: l.bucket ?? null })),
        group_fn: grouping.fn,
    };
}

/** Что применить к экрану из вида; null — вид оформление не хранит. Колонки, которых больше нет, молча убираются. */
export function screenFromLayout(saved, meta) {
    if (!saved) return null;
    const known = new Map(meta.columns.map(c => [c.key, c]));
    const present = map => Object.fromEntries(Object.entries(map ?? {}).filter(([key]) => known.has(key)));
    const dates = ["date", "datetime"];
    return {
        layout: { widths: present(saved.widths), freeze: saved.freeze === true, aggregate: saved.aggregate ?? "sum" },
        columnAggs: present(saved.column_aggregates),
        mode: saved.mode === "groups" ? "groups" : "table",
        grouping: {
            levels: (saved.group_by ?? [])
                .filter(l => known.has(l.key))
                .map(l => ({ key: l.key, bucket: l.bucket ?? (dates.includes(known.get(l.key).type) ? "day" : "month") })),
            fn: saved.group_fn ?? "sum",
        },
    };
}
