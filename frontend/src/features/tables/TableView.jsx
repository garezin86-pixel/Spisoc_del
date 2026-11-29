import { useCallback, useEffect, useRef, useState } from "react";
import { Pagination } from "../../components/Pagination";
import { useUsersMap } from "../../hooks/useUsersMap";
import { ColumnPicker } from "./ColumnPicker";
import { DataGrid } from "./DataGrid";
import { FilterBar } from "./FilterBar";
import { cellKey, createRowQueue, isCellEditable, parseCellInput, patchRow, sameValue, saveCell } from "./cellEdit";
import { getMeta, getRows, getUserTable, patchCell } from "./tablesApi";
import {
    PAGE_SIZE, columnsByKeys, loadColumnPrefs, moveColumn, nextSort, saveColumnPrefs, toggleColumn, visibleColumnKeys,
} from "./tableLogic";

const EMPTY = { items: [], total: 0, pages: 1 };
const USER_TABLE_PREFIX = "uct_";

const without = (map, key) => {
    const { [key]: _removed, ...rest } = map;
    return rest;
};

// Одна таблица: колонки из /meta, строки страницами с сервера, фильтры, сортировка, выбор колонок и правка ячеек.
// Компонент пересоздаётся при смене источника (key в родителе), поэтому состояние от прошлой таблицы не переносится.
export function TableView({ token, source, canManage = false }) {
    const [meta, setMeta] = useState(null);
    const [metaError, setMetaError] = useState(null);
    const [keys, setKeys] = useState([]);
    const [filters, setFilters] = useState([]);
    const [sort, setSort] = useState([]);
    const [page, setPage] = useState(1);
    const [data, setData] = useState(EMPTY);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState(null);
    const [reloadKey, setReloadKey] = useState(0);
    const [canEditRows, setCanEditRows] = useState(true);
    const [cellErrors, setCellErrors] = useState({});
    const [pending, setPending] = useState({});
    const { users, usersById } = useUsersMap(token);

    const requestRef = useRef(0); // номер последнего запроса: ответ устаревшего запроса не должен перезаписать свежий
    const itemsRef = useRef([]);
    const versionsRef = useRef(new Map()); // свежие версии строк, пока React ещё не перерисовал: нужны следующей правке в очереди
    const queueRef = useRef(createRowQueue());
    itemsRef.current = data.items;

    useEffect(() => {
        let cancelled = false;
        getMeta(token, source)
            .then(m => {
                if (cancelled) return;
                setMeta(m);
                setKeys(visibleColumnKeys(m, loadColumnPrefs(source)));
            })
            .catch(e => { if (!cancelled) setMetaError(e.message); });
        return () => { cancelled = true; };
    }, [token, source]);

    // Самостоятельная таблица может быть открыта только для чтения (участник без права на правку): тогда сетка не правится
    useEffect(() => {
        if (!source.startsWith(USER_TABLE_PREFIX)) return undefined;
        let cancelled = false;
        getUserTable(token, source.slice(USER_TABLE_PREFIX.length))
            .then(t => { if (!cancelled) setCanEditRows(t.can_edit_rows !== false); })
            .catch(() => {}); // не узнали — оставляем возможность править: права всё равно проверит сервер
        return () => { cancelled = true; };
    }, [token, source]);

    const keysId = keys.join(",");
    const filtersId = JSON.stringify(filters);
    const sortId = JSON.stringify(sort);
    useEffect(() => {
        if (!meta || !keys.length) return;
        const id = ++requestRef.current;
        setLoading(true);
        getRows(token, source, { columns: keys, filters, sort, page, size: PAGE_SIZE })
            .then(result => {
                if (requestRef.current !== id) return;
                if (page > result.pages && result.pages >= 1) { setPage(result.pages); return; } // страница опустела (строки удалили)
                versionsRef.current.clear(); // с сервера пришли свежие версии
                setData(result);
                setError(null);
            })
            .catch(e => { if (requestRef.current === id) setError(e.message); })
            .finally(() => { if (requestRef.current === id) setLoading(false); });
        // keysId, filtersId и sortId заменяют сами массивы: иначе запрос уходил бы при каждой перерисовке
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [token, source, meta, keysId, filtersId, sortId, page, reloadKey]);

    const editable = useCallback(column => isCellEditable(column, { canManage, canEditRows }), [canManage, canEditRows]);

    // Правка ячейки: значение разбирается сразу (ошибка остаётся в редакторе), на экране оно меняется до ответа сервера,
    // сохранение идёт в очереди строки с её свежей версией; при отказе значение возвращается, а причина показывается.
    const handleEdit = useCallback((row, column, raw) => {
        const parsed = parseCellInput(column, raw);
        if (!parsed.ok) return { ok: false, error: parsed.error };
        const current = itemsRef.current.find(r => r._id === row._id) ?? row;
        if (sameValue(current[column.key], parsed.value)) return { ok: true };

        const rowId = row._id;
        const field = column.key;
        const key = cellKey(rowId, field);
        const previous = current[field];
        setCellErrors(e => without(e, key));
        setPending(p => ({ ...p, [key]: true }));
        setData(d => ({ ...d, items: patchRow(d.items, rowId, { [field]: parsed.value }) }));

        queueRef.current
            .run(rowId, async () => {
                const version = versionsRef.current.get(rowId) ?? itemsRef.current.find(r => r._id === rowId)?._version;
                const outcome = await saveCell({
                    rowId, field, value: parsed.value, version, patchCell: payload => patchCell(token, source, payload),
                });
                if (outcome.status === "saved") versionsRef.current.set(rowId, outcome.version);
                return outcome;
            })
            .then(outcome => {
                setPending(p => without(p, key));
                if (outcome.status === "saved") {
                    setData(d => ({ ...d, items: patchRow(d.items, rowId, outcome.row) })); // и новая версия, и колонки-подписи
                    return;
                }
                setData(d => ({ ...d, items: patchRow(d.items, rowId, { [field]: previous }) }));
                setCellErrors(e => ({ ...e, [key]: outcome.message }));
                if (outcome.reload) setReloadKey(n => n + 1); // строка устарела или исчезла — берём свежую
            });
        return { ok: true };
    }, [token, source]);

    if (metaError) return <div className="alert" role="alert">{metaError}</div>;
    if (!meta) return <div className="tbl-status">Загрузка…</div>;

    const columns = columnsByKeys(meta, keys);
    const changeKeys = next => { setKeys(next); saveColumnPrefs(source, next); };
    const resetView = () => {
        saveColumnPrefs(source, null);
        setKeys(visibleColumnKeys(meta, null));
        setFilters([]);
        setSort([]);
        setPage(1);
        setError(null);
    };
    const addFilter = f => { setFilters(list => [...list, f]); setPage(1); };
    const removeFilter = i => { setFilters(list => list.filter((_, j) => j !== i)); setPage(1); };
    const clearFilters = () => { setFilters([]); setPage(1); };
    const changeSort = key => { setSort(s => nextSort(s, key)); setPage(1); };
    const errorMessages = Object.values(cellErrors);

    return (
        <div className="tbl-view">
            <div className="tbl-toolbar">
                <FilterBar columns={meta.columns} filters={filters} onAdd={addFilter} onRemove={removeFilter} onClear={clearFilters} />
                <ColumnPicker
                    allColumns={meta.columns} keys={keys} onToggle={k => changeKeys(toggleColumn(keys, k))}
                    onMove={(k, d) => changeKeys(moveColumn(keys, k, d))} onReset={() => changeKeys(visibleColumnKeys(meta, null))}
                />
            </div>

            {error && (
                <div className="alert" role="alert">
                    {error} <button type="button" className="btn btn-ghost btn-sm" onClick={resetView}>Сбросить настройки</button>
                </div>
            )}
            {errorMessages.length > 0 && (
                <div className="alert tbl-cell-alert" role="alert">
                    <span>{errorMessages[errorMessages.length - 1]}</span>
                    <button type="button" className="btn btn-ghost btn-sm" onClick={() => setCellErrors({})}>Закрыть</button>
                </div>
            )}
            {!canEditRows && <div className="tbl-hint">Эта таблица открыта только для чтения.</div>}

            {data.items.length === 0 && !loading && !error ? (
                <div className="empty-state">
                    <div className="empty-icon">📋</div>
                    <p>{filters.length ? "По этим условиям строк нет." : "В таблице пока нет строк."}</p>
                </div>
            ) : (
                <DataGrid
                    columns={columns} items={data.items} sort={sort} onSort={changeSort} loading={loading}
                    editable={editable} onEdit={handleEdit} cellErrors={cellErrors} pending={pending} users={users} usersById={usersById}
                />
            )}

            <div className="tbl-foot">
                <span className="tbl-total">Строк: {data.total}</span>
                <Pagination page={page} totalPages={data.pages} onPage={setPage} />
            </div>
        </div>
    );
}
