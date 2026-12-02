import { useCallback, useEffect, useRef, useState } from "react";
import { downloadFile } from "../../api";
import { Pagination } from "../../components/Pagination";
import { useUsersMap } from "../../hooks/useUsersMap";
import { ColumnPicker } from "./ColumnPicker";
import { DataGrid } from "./DataGrid";
import { CustomFieldsModal } from "./CustomFieldsModal";
import { FilterBar } from "./FilterBar";
import { ImportRowsModal } from "./ImportRowsModal";
import { PasteDialog } from "./PasteDialog";
import { ReportView } from "./ReportView";
import { SaveViewModal } from "./SaveViewModal";
import { TableSettingsModal } from "./TableSettingsModal";
import { cellKey, createRowQueue, isCellEditable, parseCellInput, patchRow, sameValue, saveCell } from "./cellEdit";
import { FLUSH_DELAY_MS, addEvent, emptyBatch, mergeRows, planRefresh, pruneToMeta } from "./liveSync";
import { addUserRow, deleteUserRow, deleteView, getMeta, getRows, getUserTable, listViews, patchCell, updateView } from "./tablesApi";
import { parseClipboard } from "./clipboard";
import { entityForSource } from "./customFields";
import { clearMatrix, errorsByCell, fillDownMatrix, pasteSummary, planPaste } from "./paste";
import { MODES, canExport, exportFallbackName, exportPath } from "./reports";
import { NO_VIEW, applyViewToMeta, definitionOf, droppedNotice, isDirty } from "./views";
import { ViewsBar } from "./ViewsBar";
import { lastPageAfterAdd, tableActions } from "./userTables";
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
// bus — шина событий `rows_changed` (живая синхронизация, этап 7.4); без неё таблица обновляется только вручную.
// Для своих таблиц (`uct_<id>`): «+ строка», импорт, настройки и удаление строк по правам таблицы (этап 7.5);
// onSourcesChanged — таблицу переименовали или изменили доступ, onTableDeleted — удалили.
export function TableView({ token, source, canManage = false, bus = null, onSourcesChanged, onTableDeleted }) {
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
    const [metaReloadKey, setMetaReloadKey] = useState(0);
    const [userTable, setUserTable] = useState(null); // карточка своей таблицы: права текущего пользователя
    const [dialog, setDialog] = useState(null); // import | settings | fields | save-view | rename-view
    const [views, setViews] = useState([]); // готовые, общие и личные виды этой таблицы (этап 8)
    const [activeViewKey, setActiveViewKey] = useState(null);
    const [viewNotice, setViewNotice] = useState(null);
    const [viewBusy, setViewBusy] = useState(false);
    const [mode, setMode] = useState(MODES.table); // table | report (сводка, этап 9)
    const [reportKey, setReportKey] = useState(0); // растёт, когда данные изменились и сводку надо перечитать
    const [exporting, setExporting] = useState(false);
    const [pastePlan, setPastePlan] = useState(null); // план вставки диапазона, ждущий подтверждения (этап 10)
    const [pasteNotice, setPasteNotice] = useState(null);
    const pasteMarksRef = useRef([]); // ключи ячеек, подсвеченных ошибками вставки: снимаем при закрытии окна
    const [rowBusy, setRowBusy] = useState(false);
    const [actionError, setActionError] = useState(null);
    const [cellErrors, setCellErrors] = useState({});
    const [pending, setPending] = useState({});
    const { users, usersById } = useUsersMap(token);
    const isUserTable = source.startsWith(USER_TABLE_PREFIX);
    const tableId = isUserTable ? source.slice(USER_TABLE_PREFIX.length) : null;
    const actions = isUserTable ? tableActions(userTable) : { addRow: false, importRows: false, deleteRows: false, settings: false };
    const canEditRows = isUserTable ? actions.addRow : true;
    const fieldsEntity = entityForSource(source); // у клиентов, сделок и оборудования есть свои поля; их ведут admin и manager

    const requestRef = useRef(0); // номер последнего запроса: ответ устаревшего запроса не должен перезаписать свежий
    const itemsRef = useRef([]);
    const versionsRef = useRef(new Map()); // свежие версии строк, пока React ещё не перерисовал: нужны следующей правке в очереди
    const queueRef = useRef(createRowQueue());
    const paramsRef = useRef({ keys: [], filters: [], sort: [], page: 1 });
    const pendingRef = useRef({});
    const metaLoadedRef = useRef(false); // первая загрузка /meta уже была: дальше обновляем «тихо»
    const liveSeqRef = useRef(0); // номер последнего фонового обновления строк
    const batchRef = useRef(emptyBatch());
    const timerRef = useRef(null);
    const editingRef = useRef(false);
    const flushRef = useRef(() => {});
    const modeRef = useRef(MODES.table);
    itemsRef.current = data.items;
    pendingRef.current = pending;
    modeRef.current = mode;

    // Первая загрузка берёт колонки из сохранённых настроек; повторная (событие `meta`: появилось или пропало поле)
    // оставляет выбор пользователя, убирая только то, чего в таблице больше нет. Ошибка повторной загрузки не
    // сбрасывает уже открытую таблицу: если её удалили, список таблиц обновится отдельным событием.
    useEffect(() => {
        let cancelled = false;
        const live = metaLoadedRef.current;
        getMeta(token, source)
            .then(m => {
                if (cancelled) return;
                setMeta(m);
                metaLoadedRef.current = true;
                if (!live) { setKeys(visibleColumnKeys(m, loadColumnPrefs(source))); return; }
                const next = pruneToMeta(m, paramsRef.current, visibleColumnKeys(m, null));
                if (next.keysChanged) { setKeys(next.keys); saveColumnPrefs(source, next.keys); }
                if (next.filtersChanged) setFilters(next.filters);
                if (next.sortChanged) setSort(next.sort);
            })
            .catch(e => { if (!cancelled && !live) setMetaError(e.message); });
        return () => { cancelled = true; };
    }, [token, source, metaReloadKey]);

    // Самостоятельная таблица может быть открыта только для чтения (участник без права на правку): тогда сетка не правится
    useEffect(() => {
        if (!isUserTable) return undefined;
        let cancelled = false;
        getUserTable(token, tableId)
            .then(t => { if (!cancelled) setUserTable(t); })
            .catch(() => {}); // не узнали — оставляем возможность править: права всё равно проверит сервер
        return () => { cancelled = true; };
    }, [token, source, metaReloadKey]);

    const keysId = keys.join(",");
    const filtersId = JSON.stringify(filters);
    const sortId = JSON.stringify(sort);
    paramsRef.current = { keys, filters, sort, page };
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

    // Фоновое обновление страницы по событию: без индикатора загрузки, без сброса выделения. Если за это время
    // началась обычная загрузка (смена страницы, фильтра) или более новое обновление — этот ответ устарел.
    const refreshRows = useCallback(async ({ force }) => {
        const { keys: k, filters: f, sort: s, page: p } = paramsRef.current;
        if (!k.length) return;
        const requestId = requestRef.current;
        const liveId = ++liveSeqRef.current;
        let result;
        try {
            result = await getRows(token, source, { columns: k, filters: f, sort: s, page: p, size: PAGE_SIZE });
        } catch {
            return; // фоновое обновление не критично: следующее событие или ручная перезагрузка поправят
        }
        if (requestRef.current !== requestId || liveSeqRef.current !== liveId) return;
        if (p > result.pages && result.pages >= 1) { setPage(result.pages); return; }
        const pendingRows = new Set(Object.keys(pendingRef.current).map(key => key.split(":")[0]));
        const merged = mergeRows(itemsRef.current, result.items, {
            force,
            isPending: id => pendingRows.has(String(id)),
            versionOf: row => versionsRef.current.get(row._id) ?? row._version,
        });
        for (const id of merged.replacedIds) versionsRef.current.delete(id); // у строки с сервера версия новее нашей
        setData(d => (merged.changed || d.total !== result.total || d.pages !== result.pages ? { ...result, items: merged.items } : d));
        setError(null);
    }, [token, source]);

    // События склеиваются: пачка за FLUSH_DELAY_MS — один запрос. Пока открыт редактор ячейки, строки под ним не
    // подменяем (индексы сместились бы) — применим, когда он закроется.
    const flush = useCallback(() => {
        timerRef.current = null;
        if (editingRef.current) return;
        const plan = planRefresh(batchRef.current);
        batchRef.current = emptyBatch();
        if (plan.meta) setMetaReloadKey(n => n + 1); // строки подтянутся после новых колонок
        else if (plan.rows) {
            // сводка на экране — перечитываем её, а страница строк обновится при возврате к таблице
            if (modeRef.current === MODES.report) setReportKey(n => n + 1);
            else refreshRows({ force: plan.force });
        }
    }, [refreshRows]);
    flushRef.current = flush;

    const scheduleFlush = useCallback(() => {
        clearTimeout(timerRef.current);
        timerRef.current = setTimeout(() => flushRef.current(), FLUSH_DELAY_MS);
    }, []);

    useEffect(() => {
        if (!bus) return undefined;
        const unsubscribe = bus.subscribe(event => {
            batchRef.current = addEvent(batchRef.current, event, source);
            if (batchRef.current.touched) scheduleFlush();
        });
        return () => { unsubscribe(); clearTimeout(timerRef.current); };
    }, [bus, source, scheduleFlush]);

    const handleEditingChange = useCallback(isEditing => {
        editingRef.current = isEditing;
        if (!isEditing && batchRef.current.touched) scheduleFlush();
    }, [scheduleFlush]);

    const editable = useCallback(column => isCellEditable(column, { canManage, canEditRows }), [canManage, canEditRows]);

    // Структура или данные изменились из окон (импорт, настройки): перечитываем колонки и строки сразу, не дожидаясь события
    const refreshAll = useCallback(() => { setMetaReloadKey(n => n + 1); setReloadKey(n => n + 1); }, []);

    // Виды таблицы: список не критичен — при ошибке остаётся прежний, таблица работает без него
    const loadViews = useCallback(async () => {
        try {
            const list = await listViews(token, source);
            setViews(list);
            setActiveViewKey(key => (key && !list.some(v => v.key === key) ? null : key)); // вид удалили или он стал недоступен
        } catch { /* виды недоступны — таблица всё равно открыта */ }
    }, [token, source]);
    useEffect(() => { loadViews(); }, [loadViews]);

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

    // Таблица или сводка. Пока была сводка, события строки не обновляли — при возврате перечитываем страницу.
    const switchMode = next => {
        if (next === mode) return;
        setMode(next);
        if (next === MODES.table) setReloadKey(n => n + 1);
    };
    // Выгрузка текущей таблицы: те же колонки, фильтры и сортировка, что на экране
    const exportTable = async () => {
        setExporting(true);
        setActionError(null);
        try {
            await downloadFile({ path: exportPath(source, { keys, filters, sort }), token, fallbackName: exportFallbackName(source) });
        } catch (e) {
            setActionError(e.message);
        } finally {
            setExporting(false);
        }
    };

    // Вставка диапазона из Excel и массовые правки (этап 10): очистка и заполнение вниз идут тем же путём, что вставка.
    // Одна ячейка в одну — обычная правка; остальное — окно подтверждения, сервер проверяет всё и пишет одной транзакцией.
    const startBulk = (rect, matrix) => {
        setPasteNotice(null);
        setActionError(null);
        if (Object.keys(pending).length) {
            setPasteNotice("Дождитесь сохранения предыдущих правок и повторите.");
            return;
        }
        const plan = planPaste({ columns, items: data.items, rect, matrix, isEditable: editable });
        if (plan.single) {
            handleEdit(data.items[plan.single.r], columns[plan.single.c], plan.single.raw);
            return;
        }
        if (plan.rows.length === 0 && plan.errors.length === 0) {
            setPasteNotice(plan.readOnly.length ? `Колонки только для чтения: ${plan.readOnly.join(", ")}.` : "Значения уже такие же: менять нечего.");
            return;
        }
        setPastePlan(plan);
    };
    const clearPasteMarks = () => {
        const marked = pasteMarksRef.current;
        pasteMarksRef.current = [];
        if (marked.length) setCellErrors(e => marked.reduce(without, e));
    };
    const markPasteErrors = errors => {
        clearPasteMarks();
        const marks = errorsByCell(errors);
        pasteMarksRef.current = Object.keys(marks);
        if (errors.length) setCellErrors(e => ({ ...e, ...marks }));
    };
    const closePaste = () => { clearPasteMarks(); setPastePlan(null); };
    const pasteDone = result => {
        const plan = pastePlan;
        clearPasteMarks();
        setPastePlan(null);
        setPasteNotice(pasteSummary(plan, result));
        setReloadKey(n => n + 1); // свежие значения и версии строк
    };

    // «+ строка» и удаление строки — только своих таблиц; права проверяет сервер, флаги лишь скрывают лишние кнопки
    const addRow = async () => {
        setRowBusy(true);
        setActionError(null);
        try {
            await addUserRow(token, tableId);
            setFilters([]); // пустая строка не подошла бы под условия и осталась бы невидимой
            setPage(lastPageAfterAdd(data.total, PAGE_SIZE));
            setReloadKey(n => n + 1);
        } catch (e) {
            setActionError(e.message);
        } finally {
            setRowBusy(false);
        }
    };
    const removeRow = async row => {
        if (!window.confirm(`Удалить строку ${row._id}?`)) return;
        setActionError(null);
        try {
            await deleteUserRow(token, tableId, row._id);
            setReloadKey(n => n + 1);
        } catch (e) {
            setActionError(e.message);
        }
    };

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
        setActiveViewKey(null);
        setViewNotice(null);
    };

    // Вид — набор колонок, фильтров и сортировки. Открытие вида не стирает сохранённый в браузере выбор колонок:
    // «Без вида» возвращает его. Убранное из таблицы (удалённое поле) в виде пропускается, об этом сообщается.
    const activeView = views.find(v => v.key === activeViewKey) ?? null;
    const viewDirty = activeView ? isDirty(activeView, meta, { keys, filters, sort }) : false;
    const selectView = key => {
        setError(null);
        setPage(1);
        if (key === NO_VIEW) {
            setActiveViewKey(null);
            setViewNotice(null);
            setKeys(visibleColumnKeys(meta, loadColumnPrefs(source)));
            setFilters([]);
            setSort([]);
            return;
        }
        const view = views.find(v => v.key === key);
        if (!view) return;
        const applied = applyViewToMeta(view, meta);
        setKeys(applied.keys);
        setFilters(applied.filters);
        setSort(applied.sort);
        setActiveViewKey(key);
        setViewNotice(droppedNotice(applied.dropped));
    };
    const updateActiveView = async () => {
        setViewBusy(true);
        setActionError(null);
        try {
            await updateView(token, activeView.id, definitionOf({ keys, filters, sort }));
            await loadViews();
        } catch (e) {
            setActionError(e.message);
        } finally {
            setViewBusy(false);
        }
    };
    const removeActiveView = async () => {
        if (!window.confirm(`Удалить вид «${activeView.name}»?`)) return;
        setViewBusy(true);
        setActionError(null);
        try {
            await deleteView(token, activeView.id);
            setActiveViewKey(null);
            setViewNotice(null);
            await loadViews();
        } catch (e) {
            setActionError(e.message);
        } finally {
            setViewBusy(false);
        }
    };
    const viewSaved = async saved => {
        await loadViews();
        setActiveViewKey(saved.key);
        setViewNotice(null);
    };
    const addFilter = f => { setFilters(list => [...list, f]); setPage(1); };
    const removeFilter = i => { setFilters(list => list.filter((_, j) => j !== i)); setPage(1); };
    const clearFilters = () => { setFilters([]); setPage(1); };
    const changeSort = key => { setSort(s => nextSort(s, key)); setPage(1); };
    const errorMessages = Object.values(cellErrors);

    return (
        <div className="tbl-view">
            <ViewsBar
                views={views} activeKey={activeViewKey} dirty={viewDirty} busy={viewBusy} onSelect={selectView}
                onSaveAs={() => setDialog("save-view")} onRename={() => setDialog("rename-view")}
                onUpdate={updateActiveView} onDelete={removeActiveView}
            />
            {viewNotice && (
                <div className="tbl-hint tbl-view-notice">
                    {viewNotice} <button type="button" className="btn btn-ghost btn-sm" onClick={() => setViewNotice(null)}>Понятно</button>
                </div>
            )}
            <div className="tbl-toolbar">
                <FilterBar columns={meta.columns} filters={filters} onAdd={addFilter} onRemove={removeFilter} onClear={clearFilters} />
                {canManage && fieldsEntity && (
                    <div className="tbl-actions">
                        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setDialog("fields")}>Свои поля</button>
                    </div>
                )}
                {isUserTable && (actions.addRow || actions.importRows || actions.settings) && (
                    <div className="tbl-actions">
                        {actions.addRow && <button type="button" className="btn btn-primary btn-sm" disabled={rowBusy} onClick={addRow}>+ строка</button>}
                        {actions.importRows && <button type="button" className="btn btn-ghost btn-sm" onClick={() => setDialog("import")}>Импорт из файла</button>}
                        {actions.settings && <button type="button" className="btn btn-ghost btn-sm" onClick={() => setDialog("settings")}>Настройки</button>}
                    </div>
                )}
                <div className="tbl-actions">
                    <div className="tbl-mode" role="group" aria-label="Режим показа">
                        <button type="button" className={`btn btn-sm ${mode === MODES.table ? "btn-primary" : "btn-ghost"}`} aria-pressed={mode === MODES.table} onClick={() => switchMode(MODES.table)}>Таблица</button>
                        <button type="button" className={`btn btn-sm ${mode === MODES.report ? "btn-primary" : "btn-ghost"}`} aria-pressed={mode === MODES.report} onClick={() => switchMode(MODES.report)}>Сводка</button>
                    </div>
                    {mode === MODES.table && canExport({ source, canManage }) && (
                        <button type="button" className="btn btn-ghost btn-sm" disabled={exporting} onClick={exportTable}>{exporting ? "Готовлю…" : "Выгрузить CSV"}</button>
                    )}
                </div>
                {mode === MODES.table && (
                    <ColumnPicker
                        allColumns={meta.columns} keys={keys} onToggle={k => changeKeys(toggleColumn(keys, k))}
                        onMove={(k, d) => changeKeys(moveColumn(keys, k, d))} onReset={() => changeKeys(visibleColumnKeys(meta, null))}
                    />
                )}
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
            {pasteNotice && (
                <div className="tbl-hint tbl-view-notice">
                    {pasteNotice} <button type="button" className="btn btn-ghost btn-sm" onClick={() => setPasteNotice(null)}>Понятно</button>
                </div>
            )}
            {actionError && (
                <div className="alert tbl-cell-alert" role="alert">
                    <span>{actionError}</span>
                    <button type="button" className="btn btn-ghost btn-sm" onClick={() => setActionError(null)}>Закрыть</button>
                </div>
            )}
            {isUserTable && userTable && !canEditRows && <div className="tbl-hint">Эта таблица открыта только для чтения.</div>}

            {mode === MODES.report && (
                <ReportView token={token} source={source} meta={meta} filters={filters} canManage={canManage} refreshKey={reportKey} />
            )}

            {mode === MODES.table && (data.items.length === 0 && !loading && !error ? (
                <div className="empty-state">
                    <div className="empty-icon">📋</div>
                    <p>{filters.length ? "По этим условиям строк нет." : "В таблице пока нет строк."}</p>
                </div>
            ) : (
                <DataGrid
                    columns={columns} items={data.items} sort={sort} onSort={changeSort} loading={loading}
                    editable={editable} onEdit={handleEdit} cellErrors={cellErrors} pending={pending} users={users} usersById={usersById}
                    onEditingChange={handleEditingChange} onDeleteRow={isUserTable && actions.deleteRows ? removeRow : undefined}
                    onPasteText={(rect, text) => startBulk(rect, parseClipboard(text))}
                    onClearRange={rect => startBulk(rect, clearMatrix(rect))}
                    onFillDown={rect => startBulk(rect, fillDownMatrix({ columns, items: data.items, rect }))}
                />
            ))}

            {mode === MODES.table && (
                <div className="tbl-foot">
                    <span className="tbl-total">Строк: {data.total}</span>
                    <Pagination page={page} totalPages={data.pages} onPage={setPage} />
                </div>
            )}

            {pastePlan && (
                <PasteDialog
                    token={token} source={source} plan={pastePlan} columns={columns}
                    onErrors={markPasteErrors} onClose={closePaste} onDone={pasteDone}
                />
            )}
            {(dialog === "save-view" || dialog === "rename-view") && (
                <SaveViewModal
                    token={token} mode={dialog === "rename-view" ? "rename" : "create"} source={source}
                    definition={definitionOf({ keys, filters, sort })} view={dialog === "rename-view" ? activeView : null}
                    canShare={canManage} onClose={() => setDialog(null)} onSaved={viewSaved}
                />
            )}
            {dialog === "import" && userTable && (
                <ImportRowsModal
                    token={token} table={userTable} onClose={() => setDialog(null)}
                    onImported={() => { setFilters([]); setPage(1); refreshAll(); }}
                />
            )}
            {dialog === "fields" && fieldsEntity && (
                <CustomFieldsModal token={token} initialEntity={fieldsEntity} onClose={() => setDialog(null)} onChanged={refreshAll} />
            )}
            {dialog === "settings" && (
                <TableSettingsModal
                    token={token} tableId={tableId} users={users} canAssignOwner={canManage} onClose={() => setDialog(null)}
                    onChanged={() => { refreshAll(); onSourcesChanged?.(); }}
                    onDeleted={() => onTableDeleted?.()}
                />
            )}
        </div>
    );
}
