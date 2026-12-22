// Меню заголовка колонки (правый клик или кнопка ▾): состав пунктов по состоянию колонки. Чистая логика без React.
// Файл назван не columnMenu.js нарочно: рядом лежит ColumnMenu.jsx, а Windows и macOS не различают регистр в именах,
// и импорт "./ColumnMenu" находил бы этот файл вместо компонента.
import { AGGREGATES } from "./layout";
import { MAX_SORTS } from "./tableLogic";

const SORT_LABELS = {
    number: ["Сначала меньшие", "Сначала большие"],
    date: ["Сначала старые", "Сначала новые"],
    datetime: ["Сначала старые", "Сначала новые"],
    boolean: ["Сначала «Нет»", "Сначала «Да»"],
};
const TEXT_SORT = ["От А до Я", "От Я до А"];

/**
 * Пункты меню колонки. Каждый: { id, label, kind: "action" | "radio" | "heading" | "separator", checked?, disabled? }.
 * `aggregate` — функция итога колонки (нужна только числовой колонке, у остальных null).
 */
export function buildMenuItems({
    column, sortDir = null, sortCount = 0, canHide = true, isFirst = false, frozen = false, hasWidth = false, aggregate = null,
    canMoveLeft = false, canMoveRight = false, canFilter = false, canSelect = false,
}) {
    const [asc, desc] = SORT_LABELS[column.type] ?? TEXT_SORT;
    const sortable = !!column.sortable;
    const items = [
        { id: "sort-asc", kind: "radio", label: asc, checked: sortDir === "asc", disabled: !sortable },
        { id: "sort-desc", kind: "radio", label: desc, checked: sortDir === "desc", disabled: !sortable },
    ];
    // Несколько ключей сортировки (сервер принимает до MAX_SORTS): добавить колонку, не трогая остальные
    if (sortable && sortCount > 0 && (sortDir || sortCount < MAX_SORTS)) {
        const verb = sortDir ? "Изменить в сортировке" : "Добавить к сортировке";
        items.push(
            { id: "sort-add-asc", kind: "action", label: `${verb}: ${asc.toLowerCase()}` },
            { id: "sort-add-desc", kind: "action", label: `${verb}: ${desc.toLowerCase()}` },
        );
    }
    if (sortDir && sortCount > 1) items.push({ id: "sort-remove", kind: "action", label: "Убрать из сортировки" });
    if (sortDir) items.push({ id: "sort-clear", kind: "action", label: "Сбросить сортировку" });
    items.push({ kind: "separator" });
    if (canFilter) items.push({ id: "filter", kind: "action", label: "Фильтр по этой колонке…" });
    if (canSelect) items.push({ id: "select-column", kind: "action", label: "Выделить колонку (для копирования)" });
    if (canFilter || canSelect) items.push({ kind: "separator" });
    items.push(
        { id: "move-left", kind: "action", label: "Сдвинуть влево", disabled: !canMoveLeft },
        { id: "move-right", kind: "action", label: "Сдвинуть вправо", disabled: !canMoveRight },
    );
    if (isFirst) items.push({ id: "freeze", kind: "action", label: frozen ? "Открепить первую колонку" : "Закрепить первую колонку" });
    if (hasWidth) items.push({ id: "reset-width", kind: "action", label: "Сбросить ширину" });
    items.push({ id: "hide", kind: "action", label: "Скрыть колонку", disabled: !canHide });
    if (aggregate) {
        items.push({ kind: "separator" }, { kind: "heading", label: "Итог внизу" });
        for (const fn of AGGREGATES) items.push({ id: `agg-${fn.key}`, kind: "radio", label: fn.label, checked: aggregate === fn.key });
    }
    return items;
}

/** Разбор id пункта «итог»: "agg-sum" → "sum", иначе null. */
export const aggregateOfItem = id => (id?.startsWith("agg-") ? id.slice(4) : null);
