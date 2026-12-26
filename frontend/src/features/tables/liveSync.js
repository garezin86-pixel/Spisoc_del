// Живая синхронизация таблиц (этап 7.4): разбор событий `rows_changed`, склейка пачки в один запрос, слияние свежих
// строк с тем, что на экране, и отсев собственного эха по версии строки. Без React и без браузера — покрыто тестами
// (liveSync.test.js). Формат события описан в src/db/rows_changed.py:
//   { source, ids, reload, meta, sources } — источник таблицы (null — про список таблиц), изменённые строки,
//   «перечитать страницу целиком», «изменились колонки», «изменился список таблиц».

import { pruneFilters } from "./filterTree";

/** Пауза, за которую события склеиваются в один запрос (как у списка задач и чата). */
export const FLUSH_DELAY_MS = 300;

/**
 * Шина событий: App получает `rows_changed` по WebSocket и раздаёт подписчикам (список таблиц, открытая таблица).
 * Через шину, а не через состояние React: два события в одном такте не должны затереть друг друга.
 */
export function createEventBus() {
    const listeners = new Set();
    return {
        subscribe(listener) {
            listeners.add(listener);
            return () => listeners.delete(listener);
        },
        emit(data) {
            for (const listener of [...listeners]) {
                try { listener(data); } catch { /* подписчик не должен ломать остальных */ }
            }
        },
    };
}

/** Пустая пачка событий. `touched` — в пачке есть событие про открытую таблицу. */
export function emptyBatch() {
    return { ids: new Set(), reload: false, meta: false, sources: false, touched: false };
}

/**
 * Добавляет событие в пачку (возвращает новую). `source` — открытая таблица; null — подписчик следит только за
 * списком таблиц. События про другие таблицы пропускаются. Событие `reconnected` (сокет переподключился и часть
 * событий могла потеряться) требует перечитать всё.
 */
export function addEvent(batch, data, source) {
    if (!data) return batch;
    if (data.reconnected) return { ...batch, ids: new Set(batch.ids), reload: true, meta: true, sources: true, touched: true };
    const next = { ...batch, ids: new Set(batch.ids), sources: batch.sources || data.sources === true };
    if (source != null && data.source === source) {
        for (const id of data.ids ?? []) next.ids.add(id);
        next.reload = next.reload || data.reload === true;
        next.meta = next.meta || data.meta === true;
        next.touched = true;
    }
    return next;
}

/**
 * Что делать с пачкой. Изменились колонки — перечитываем /meta (строки подтянутся следом), иначе сразу строки:
 * `force` — слишком много или неизвестно что изменилось, заменяем страницу целиком; без него обновляются только
 * строки с другой версией.
 */
export function planRefresh(batch) {
    const meta = batch.touched && batch.meta;
    return {
        sources: batch.sources,
        meta,
        rows: batch.touched && !meta && (batch.reload || batch.ids.size > 0),
        force: batch.reload,
    };
}

/** Нужно ли перечитать список таблиц (создана, удалена, переименована, изменён доступ или переподключились). */
export function needsSourcesReload(data) {
    return data?.sources === true || data?.reconnected === true;
}

/**
 * Сливает свежую страницу с тем, что на экране.
 *  · строка с несохранёнными правками остаётся как есть: её значения заменит ответ сервера на правку;
 *  · строка с той же версией остаётся прежним объектом — так отсеивается собственное эхо (мы сами только что
 *    сохранили эту версию) и экран не перерисовывается зря; `force` отключает это для связанных колонок
 *    (имя клиента в сделках не меняет версию сделки);
 *  · остальные берутся с сервера. Порядок и состав — как на сервере (появились, пропали, переехали).
 * `isPending(rowId)` — есть ли у строки несохранённые правки; `versionOf(row)` — самая свежая известная версия.
 */
export function mergeRows(localItems, freshItems, { isPending = () => false, versionOf = row => row._version, force = false } = {}) {
    const localById = new Map(localItems.map(row => [row._id, row]));
    const replacedIds = [];
    let changed = localItems.length !== freshItems.length;
    const items = freshItems.map((fresh, index) => {
        const local = localById.get(fresh._id);
        let result = fresh;
        if (local && isPending(local._id)) result = local;
        else if (local && !force && versionOf(local) === fresh._version) result = local;
        if (result === fresh) replacedIds.push(fresh._id);
        if (result !== localItems[index]) changed = true;
        return result;
    });
    return { items, changed, replacedIds };
}

/** Колонки, фильтры и сортировка без того, чего в новом /meta больше нет (поле удалили). */
export function pruneToMeta(meta, { keys, filters, sort }, fallbackKeys) {
    const known = new Set(meta.columns.map(c => c.key));
    let nextKeys = keys.filter(k => known.has(k));
    if (!nextKeys.length) nextKeys = fallbackKeys;
    // после смены типа колонки старая операция может быть неприменима: такое условие тоже убирается
    const ops = new Map(meta.columns.map(c => [c.key, c.ops]));
    const nextFilters = pruneFilters(filters, known, f => !ops.get(f.field)?.length || ops.get(f.field).includes(f.op));
    const nextSort = sort.filter(s => known.has(s.field));
    return {
        keys: nextKeys,
        filters: nextFilters,
        sort: nextSort,
        filtersChanged: nextFilters !== filters,
        sortChanged: nextSort.length !== sort.length,
        keysChanged: nextKeys.length !== keys.length || nextKeys.some((k, i) => k !== keys[i]),
    };
}
