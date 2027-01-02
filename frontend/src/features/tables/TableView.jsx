import { useCallback, useEffect, useRef, useState } from "react";
import { downloadFile } from "../../api";
import { Pagination } from "../../components/Pagination";
import { useUsersMap } from "../../hooks/useUsersMap";
import { ColumnPicker } from "./ColumnPicker";
import { DataGrid } from "./DataGrid";
import { CustomFieldsModal } from "./CustomFieldsModal";
import { FilterBar } from "./FilterBar";
import { countConditions } from "./filterTree";
import { ImportRowsModal } from "./ImportRowsModal";
import { PasteDialog } from "./PasteDialog";
import { CellHistoryModal } from "./CellHistoryModal";
import { RulesModal } from "./RulesModal";
import { RowDiscussionModal } from "./RowDiscussionModal";
import { LinksModal, RelationPicker } from "./RelationModals";
import { ManageTableModal } from "./ManageTableModal";
import { SelectionModal } from "./TableSourceModals";
import { DENSITIES, HOTKEYS, loadDensity, rowPosition, saveDensity, screenShortcut } from "./viewPrefs";
import { DuplicatesModal } from "./DuplicatesModal";
import { RowFormModal } from "./RowFormModal";
import { loadColumnAggregates, saveColumnAggregates, withColumnAggregate } from "./columnAggregates";
import { loadRules, saveRules } from "./conditional";
import { ReportView } from "./ReportView";
import { GroupsView } from "./GroupsView";
import { SaveViewModal } from "./SaveViewModal";
import { TableSettingsModal } from "./TableSettingsModal";
import { cellKey, createRowQueue, isCellEditable, parseCellInput, patchRow, sameValue, saveCell } from "./cellEdit";
import { FLUSH_DELAY_MS, addEvent, emptyBatch, mergeRows, planRefresh, pruneToMeta } from "./liveSync";
import {
    addUserRow, deleteUserRow, duplicateUserRow, deleteView, getMeta, getRows, getSharedRules, getTotals, getUserTable, setSharedRules, listViews, setDefaultView, pasteCells, patchCell, restoreUserRow, setFills, updateView,
} from "./tablesApi";
import { parseClipboard } from "./clipboard";
import { entityForSource } from "./customFields";
import { clearMatrix, describeError, errorsByCell, fillDownMatrix, pasteSummary, planPaste } from "./paste";
import { MODES, canExport, exportFallbackName, exportPath } from "./reports";
import { NO_VIEW, applyViewToMeta, definitionOf, droppedNotice, emptyGrouping, isDirty, screenFromLayout, viewLayout } from "./views";
import { ViewsBar } from "./ViewsBar";
import { fieldsForCopy, fieldsForNewRow, lastPageAfterAdd, tableActions } from "./userTables";
import {
    canRedo, canUndo, cellsPayload, commit, describeEntry, emptyHistory, fillsAfter, fillsPayload, pasteEntry, peek, record, rowsAction,
} from "./history";
import {
    AGGREGATES, applyFills, emptyLayout, isSummable, loadLayout, saveLayout, withSnapshot, withWidth,
} from "./layout";
import {
    PAGE_SIZE, columnsByKeys, loadColumnPrefs, moveColumn, nextSort, nextSortMulti, removeSortKey, reorderColumn, saveColumnPrefs, setSortKey,
    toggleColumn, visibleColumnKeys,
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
export function TableView({ token, source, canManage = false, bus = null, onSourcesChanged, onTableDeleted, onTableCreated, onOpenTask, onOpenRecord, initialFilters }) {
    const [meta, setMeta] = useState(null);
    const [metaError, setMetaError] = useState(null);
    const [keys, setKeys] = useState([]);
    const [filters, setFilters] = useState(() => initialFilters ?? []);
    const [picking, setPicking] = useState(null); // { row, column } — выбор записей связи
    const [linksRow, setLinksRow] = useState(null);
    const [talkRow, setTalkRow] = useState(null); // строка, чьи комментарии и файлы открыты
    const [sharedKey, setSharedKey] = useState(0); // кто-то изменил общие правила или виды // номер строки, чьи связи показаны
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
    const [grouping, setGrouping] = useState(emptyGrouping); // уровни и функция режима «Группы»
    const [layoutBase, setLayoutBase] = useState(null); // оформление в момент открытия вида: с ним сравнивается «изменён»
    const [copyOf, setCopyOf] = useState(null); // вид, который копируют
    const startedRef = useRef(false); // стартовый вид открывается один раз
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
    const [search, setSearch] = useState(""); // что набрано в поле
    const [searchQuery, setSearchQuery] = useState(""); // что ушло на сервер (после паузы в наборе)
    const [layout, setLayout] = useState(() => loadLayout(source)); // ширины, закрепление, функция итогов: хранится в браузере
    const [totals, setTotals] = useState(null);
    const [totalsKey, setTotalsKey] = useState(0); // растёт, когда значения изменились и итоги надо пересчитать
    const [history, setHistory] = useState(emptyHistory); // отмена и повтор (Ctrl+Z / Ctrl+Y)
    const [historyBusy, setHistoryBusy] = useState(false);
    const [rules, setRules] = useState(() => loadRules(source)); // условное форматирование: хранится в браузере по источнику
    const [showRules, setShowRules] = useState(false);
    const [density, setDensity] = useState(loadDensity);
    const [fullscreen, setFullscreen] = useState(false);
    const [showKeys, setShowKeys] = useState(false);
    const [gotoText, setGotoText] = useState("");
    const [jump, setJump] = useState(null); // { page, index, n }
    const searchRef = useRef(null);
    const gotoRef = useRef(null);
    useEffect(() => {
        const onKey = e => {
            const action = screenShortcut(e);
            if (action) {
                e.preventDefault();
                if (action === "fullscreen") setFullscreen(f => !f);
                else (action === "search" ? searchRef : gotoRef).current?.focus();
            } else if (e.key === "Escape" && !e.defaultPrevented && !/^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName)) {
                setFullscreen(false);
            }
        };
        window.addEventListener("keydown", onKey);
        return () => window.removeEventListener("keydown", onKey);
    }, []);
    const [warnings, setWarnings] = useState([]); // нарушения колонок в режиме «предупреждение»
    const [shared, setShared] = useState({ rules: [], can_edit: false }); // общие правила с сервера
    // перечитываются при открытии таблицы и окна правил; без них таблица работает как раньше
    useEffect(() => {
        let cancelled = false;
        getSharedRules(token, source)
            .then(r => { if (!cancelled) setShared(r); })
            .catch(() => {});
        return () => { cancelled = true; };
    }, [token, source, showRules, sharedKey]);
    const saveShared = async next => setShared(await setSharedRules(token, source, next));
    const [historyCell, setHistoryCell] = useState(null); // { rowId, key } — открыта «История изменений ячейки»
    const [filterRequest, setFilterRequest] = useState(null); // из меню колонки: «Фильтр по этой колонке»
    const [columnAggs, setColumnAggs] = useState(() => loadColumnAggregates(source)); // функция итога для каждой колонки отдельно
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
    const paramsRef = useRef({ keys: [], filters: [], sort: [], search: "", page: 1 });
    const layoutRef = useRef(layout);
    layoutRef.current = layout;
    const historyRef = useRef(history);
    historyRef.current = history;
    const pasteEntryRef = useRef(null); // запись истории для вставки, ждущей подтверждения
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
    paramsRef.current = { keys, filters, sort, search: searchQuery, page };
    useEffect(() => {
        if (!meta || !keys.length) return;
        const id = ++requestRef.current;
        setLoading(true);
        getRows(token, source, { columns: keys, filters, sort, search: searchQuery, page, size: PAGE_SIZE })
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
    }, [token, source, meta, keysId, filtersId, sortId, searchQuery, page, reloadKey]);

    // Поиск уходит на сервер после паузы в наборе, а не на каждую букву
    useEffect(() => {
        const text = search.trim();
        if (text === searchQuery) return undefined;
        const timer = setTimeout(() => { setSearchQuery(text); setPage(1); }, 350);
        return () => clearTimeout(timer);
    }, [search, searchQuery]);

    // Итоги по ВСЕМ строкам под фильтрами и поиском, не по странице. Сбой итогов не мешает таблице: строка просто не показывается.
    useEffect(() => {
        if (!meta || mode !== MODES.table || !keys.length) { setTotals(null); return undefined; }
        if (!columnsByKeys(meta, keys).some(isSummable)) { setTotals(null); return undefined; }
        let cancelled = false;
        getTotals(token, source, { columns: keys, filters, search: searchQuery })
            .then(t => { if (!cancelled) setTotals(t); })
            .catch(() => { if (!cancelled) setTotals(null); });
        return () => { cancelled = true; };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [token, source, meta, mode, keysId, filtersId, searchQuery, totalsKey, reloadKey]);

    // Фоновое обновление страницы по событию: без индикатора загрузки, без сброса выделения. Если за это время
    // началась обычная загрузка (смена страницы, фильтра) или более новое обновление — этот ответ устарел.
    const refreshRows = useCallback(async ({ force }) => {
        const { keys: k, filters: f, sort: s, search: q, page: p } = paramsRef.current;
        if (!k.length) return;
        const requestId = requestRef.current;
        const liveId = ++liveSeqRef.current;
        let result;
        try {
            result = await getRows(token, source, { columns: k, filters: f, sort: s, search: q, page: p, size: PAGE_SIZE });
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
        setData(d => (
            merged.changed || d.total !== result.total || d.pages !== result.pages
            || JSON.stringify(d.fills ?? {}) !== JSON.stringify(result.fills ?? {})
                ? { ...result, items: merged.items } : d
        ));
        if (merged.changed) setTotalsKey(n => n + 1);
        setError(null);
    }, [token, source]);

    // События склеиваются: пачка за FLUSH_DELAY_MS — один запрос. Пока открыт редактор ячейки, строки под ним не
    // подменяем (индексы сместились бы) — применим, когда он закроется.
    const flush = useCallback(() => {
        timerRef.current = null;
        if (editingRef.current) return;
        const plan = planRefresh(batchRef.current);
        batchRef.current = emptyBatch();
        if (plan.meta) {
            setMetaReloadKey(n => n + 1); // строки подтянутся после новых колонок
            setSharedKey(n => n + 1);
        }
        else if (plan.rows) {
            // сводка на экране — перечитываем её, а страница строк обновится при возврате к таблице
            if (modeRef.current !== MODES.table) setReportKey(n => n + 1);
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
    // История: действие попадает в неё только после того, как сервер его принял
    const changeHistory = useCallback(change => {
        const next = change(historyRef.current);
        historyRef.current = next;
        setHistory(next);
    }, []);
    const remember = useCallback(entry => changeHistory(h => record(h, entry)), [changeHistory]);

    const refreshAll = useCallback(() => {
        setMetaReloadKey(n => n + 1);
        setReloadKey(n => n + 1);
        changeHistory(() => emptyHistory()); // структура могла измениться (импорт, поля): старые записи недостоверны
    }, [changeHistory]);

    // Виды таблицы: список не критичен — при ошибке остаётся прежний, таблица работает без него
    const loadViews = useCallback(async () => {
        try {
            const list = await listViews(token, source);
            setViews(list);
            setActiveViewKey(key => (key && !list.some(v => v.key === key) ? null : key)); // вид удалили или он стал недоступен
        } catch { /* виды недоступны — таблица всё равно открыта */ }
    }, [token, source]);
    useEffect(() => { loadViews(); }, [loadViews, sharedKey]);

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
                    setWarnings(outcome.warnings ?? []);
                    setData(d => ({ ...d, items: patchRow(d.items, rowId, outcome.row) })); // и новая версия, и колонки-подписи
                    setTotalsKey(n => n + 1);
                    remember({ kind: "cells", label: "правка ячейки", changes: [{ rowId, field, before: previous ?? null, after: parsed.value }] });
                    return;
                }
                setData(d => ({ ...d, items: patchRow(d.items, rowId, { [field]: previous }) }));
                setCellErrors(e => ({ ...e, [key]: outcome.message }));
                if (outcome.reload) setReloadKey(n => n + 1); // строка устарела или исчезла — берём свежую
            });
        return { ok: true };
    }, [token, source, remember]);

    // Оформление: ширина колонки, закрепление, функция итогов. Запоминается в браузере, когда действие закончено.
    const updateLayout = useCallback((change, persist = true) => {
        const next = change(layoutRef.current);
        layoutRef.current = next;
        setLayout(next);
        if (persist) saveLayout(source, next);
    }, [source]);
    const resizeColumn = useCallback((key, width, snapshot, final) => {
        updateLayout(l => withWidth(withSnapshot(l, snapshot), key, width), final);
    }, [updateLayout]);
    const resetWidth = useCallback(key => updateLayout(l => withWidth(l, key, null)), [updateLayout]);

    // Заливка выделенных ячеек: на экране сразу, на сервере одной транзакцией; при отказе возвращаем прежнюю
    const paintCells = useCallback((cells, color) => {
        if (!cells.length) return;
        const before = data.fills ?? {};
        // Прежние цвета снимаются сразу, до запроса: к его ответу данные на экране уже могут быть другими
        const changes = cells.map(({ row_id: rowId, field }) => ({ rowId, field, before: before[String(rowId)]?.[field] ?? null, after: color }));
        setActionError(null);
        setData(d => ({ ...d, fills: applyFills(d.fills, cells, color) }));
        setFills(token, source, cells.map(({ row_id: rowId, field }) => ({ row_id: rowId, field, color })))
            .then(() => remember({ kind: "fills", label: color ? "заливка" : "снятие заливки", changes }))
            .catch(e => {
                setData(d => ({ ...d, fills: before }));
                setActionError(e.message);
            });
    }, [token, source, data.fills, remember]);

    // Таблица или сводка. Пока была сводка, события строки не обновляли — при возврате перечитываем страницу.
    const switchMode = next => {
        if (next === mode) return;
        setMode(next);
        if (next === MODES.table) setReloadKey(n => n + 1);
    };
    // Выгрузка текущей таблицы: те же колонки, фильтры и сортировка, что на экране
    const exportTable = async (format = "csv") => {
        setExporting(true);
        setActionError(null);
        try {
            await downloadFile({
                path: exportPath(source, { keys, filters, sort, search: searchQuery, format }), token, fallbackName: exportFallbackName(source, false, format),
            });
        } catch (e) {
            setActionError(e.message);
        } finally {
            setExporting(false);
        }
    };

    // Вставка диапазона из Excel и массовые правки (этап 10): очистка и заполнение вниз идут тем же путём, что вставка.
    // Одна ячейка в одну — обычная правка; остальное — окно подтверждения, сервер проверяет всё и пишет одной транзакцией.
    const startBulk = (rect, matrix, bulkLabel = "вставка") => {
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
        pasteEntryRef.current = pasteEntry(plan, data.items, bulkLabel);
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
    const closePaste = () => { clearPasteMarks(); pasteEntryRef.current = null; setPastePlan(null); };
    const pasteDone = result => {
        setWarnings(result?.warnings ?? []);
        const plan = pastePlan;
        clearPasteMarks();
        setPastePlan(null);
        if (pasteEntryRef.current) remember(pasteEntryRef.current);
        pasteEntryRef.current = null;
        setPasteNotice(pasteSummary(plan, result));
        setReloadKey(n => n + 1); // свежие значения и версии строк
    };

    // «+ строка» и удаление строки — только своих таблиц; права проверяет сервер, флаги лишь скрывают лишние кнопки
    const [rowForm, setRowForm] = useState(null); // { title, fields, create } — спросить обязательные значения
    const rowAdded = created => {
        if (created?.id) remember({ kind: "rows", op: "add", label: "добавление строки", rowIds: [created.id] });
        setWarnings(created?.warnings ?? []);
        setFilters([]); // новая строка могла бы не подойти под условия и остаться невидимой
        setPage(lastPageAfterAdd(data.total, PAGE_SIZE));
        setReloadKey(n => n + 1);
    };
    // Если обязательные значения нужны — сначала форма; ошибку тогда показывает она
    const startRow = async (title, fields, create) => {
        if (fields.length) { setRowForm({ title, fields, create }); return; }
        setRowBusy(true);
        setActionError(null);
        try {
            rowAdded(await create({}));
        } catch (e) {
            setActionError(e.message);
        } finally {
            setRowBusy(false);
        }
    };
    const addRow = () => startRow("Новая строка", fieldsForNewRow(userTable?.columns ?? []), values => addUserRow(token, tableId, values));
    const copyRow = row => startRow(`Копия строки № ${row._id}`, fieldsForCopy(userTable?.columns ?? []), values => duplicateUserRow(token, tableId, row._id, values));
    const removeRow = async row => {
        if (!window.confirm(`Удалить строку ${row._id}?`)) return;
        setActionError(null);
        try {
            await deleteUserRow(token, tableId, row._id);
            remember({ kind: "rows", op: "delete", label: "удаление строки", rowIds: [row._id] });
            setReloadKey(n => n + 1);
        } catch (e) {
            setActionError(e.message);
        }
    };

    // хук стоит до ранних return; саму функцию назначает отрисовка ниже
    const startRef = useRef(null);
    useEffect(() => { startRef.current?.(); }, [meta, views, keys]);

    if (metaError) return <div className="alert" role="alert">{metaError}</div>;
    if (!meta) return <div className="tbl-status">Загрузка…</div>;

    const columns = columnsByKeys(meta, keys);

    // Отмена и повтор: правки и вставка уходят на сервер той же атомарной вставкой (с проверкой версий строк),
    // заливка — тем же запросом заливки. Не получилось (строку изменили или удалили) — запись остаётся, причина видна.
    const applyHistory = async direction => {
        const entry = peek(historyRef.current, direction);
        if (!entry || historyBusy) return;
        if (Object.keys(pendingRef.current).length) {
            setPasteNotice("Дождитесь сохранения предыдущих правок и повторите.");
            return;
        }
        setHistoryBusy(true);
        setActionError(null);
        setPasteNotice(null);
        try {
            if (entry.kind === "rows") {
                // Строки удаляются мягко, поэтому «вернуть» возвращает ту же строку с теми же значениями и номером
                const act = rowsAction(entry, direction) === "delete" ? deleteUserRow : restoreUserRow;
                for (const rowId of entry.rowIds) await act(token, tableId, rowId);
                versionsRef.current.clear();
                setReloadKey(n => n + 1);
                setTotalsKey(n => n + 1);
                setReportKey(n => n + 1);
            } else if (entry.kind === "fills") {
                const before = data.fills ?? {};
                setData(d => ({ ...d, fills: fillsAfter(d.fills, entry, direction) }));
                try {
                    await setFills(token, source, fillsPayload(entry, direction));
                } catch (e) {
                    setData(d => ({ ...d, fills: before }));
                    throw e;
                }
            } else {
                const versionOf = rowId => versionsRef.current.get(rowId) ?? itemsRef.current.find(r => r._id === rowId)?._version ?? null;
                const result = await pasteCells(token, source, { rows: cellsPayload(entry, direction, versionOf), dryRun: false });
                if (!result.applied) {
                    const first = result.errors?.[0];
                    setActionError(`${direction === "undo" ? "Отменить" : "Повторить"} не удалось: ${first ? describeError(first, columns) : "значения не подошли"}. Данные могли измениться.`);
                    return;
                }
                versionsRef.current.clear();
                await refreshRows({ force: true });
                setTotalsKey(n => n + 1);
                setReportKey(n => n + 1);
            }
            changeHistory(h => commit(h, direction));
        } catch (e) {
            setActionError(e.message);
        } finally {
            setHistoryBusy(false);
        }
    };
    const changeKeys = next => { setKeys(next); saveColumnPrefs(source, next); };
    const resetView = () => {
        setSearch("");
        setSearchQuery("");
        saveColumnPrefs(source, null);
        setKeys(visibleColumnKeys(meta, null));
        setFilters([]);
        setSort([]);
        setPage(1);
        setError(null);
        setActiveViewKey(null);
        setViewNotice(null);
        setLayoutBase(null);
    };

    // Вид — набор колонок, фильтров и сортировки. Открытие вида не стирает сохранённый в браузере выбор колонок:
    // «Без вида» возвращает его. Убранное из таблицы (удалённое поле) в виде пропускается, об этом сообщается.
    const activeView = views.find(v => v.key === activeViewKey) ?? null;
    const screen = () => viewLayout({ keys, layout, columnAggs, mode, grouping });
    const current = () => definitionOf({ keys, filters, sort, layout: screen() });
    const viewDirty = activeView
        ? isDirty(activeView, meta, { keys, filters, sort }) || (layoutBase !== null && JSON.stringify(screen()) !== layoutBase)
        : false;
    // Оформление вида не переписывает сохранённое в браузере: «Без вида» возвращает личные настройки
    const applyScreen = next => {
        setLayout(next.layout);
        setColumnAggs(next.columnAggs);
        setGrouping(next.grouping);
        switchMode(next.mode);
    };
    const selectView = key => {
        setError(null);
        setPage(1);
        if (key === NO_VIEW) {
            setActiveViewKey(null);
            setViewNotice(null);
            setKeys(visibleColumnKeys(meta, loadColumnPrefs(source)));
            setFilters([]);
            setSort([]);
            applyScreen({ layout: loadLayout(source), columnAggs: loadColumnAggregates(source), grouping: emptyGrouping(), mode: MODES.table });
            setLayoutBase(null);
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
        const saved = screenFromLayout(view.layout, meta);
        if (saved) applyScreen(saved);
        // вид без оформления (старый или готовый) оставляет экран как есть
        setLayoutBase(JSON.stringify(viewLayout({ keys: applied.keys, mode, layout, columnAggs, grouping, ...saved })));
    };
    // Стартовый вид: когда загрузились колонки и виды и человек ещё ничего не менял. Ref — один раз на открытие.
    startRef.current = () => {
        if (startedRef.current || !meta || !views.length || !keys.length) return;
        startedRef.current = true;
        const start = views.find(v => v.is_default);
        if (start && !activeViewKey && !countConditions(filters) && !sort.length) selectView(start.key);
    };
    const updateActiveView = async () => {
        setViewBusy(true);
        setActionError(null);
        try {
            await updateView(token, activeView.id, current());
            setLayoutBase(JSON.stringify(screen()));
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
        setLayoutBase(JSON.stringify(screen()));
    };
    const toggleDefault = async () => {
        setViewBusy(true);
        setActionError(null);
        try {
            await setDefaultView(token, source, activeView.is_default ? null : activeView.key);
            await loadViews();
        } catch (e) {
            setActionError(e.message);
        } finally {
            setViewBusy(false);
        }
    };
    const changeFilters = next => { setFilters(next); setPage(1); };
    const clearFilters = () => { setFilters([]); setPage(1); };
    const changeSort = (key, { multi = false } = {}) => { setSort(s => (multi ? nextSortMulti(s, key) : nextSort(s, key))); setPage(1); };
    // Меню заголовка: сортировка сразу в нужную сторону (или сброс), скрытие колонки, итог для колонки
    const setSortFor = (key, direction, { add = false, remove = false } = {}) => {
        setSort(s => (remove ? removeSortKey(s, key) : direction ? setSortKey(s, key, direction, { add }) : []));
        setPage(1);
    };
    const moveColumnBy = (key, delta) => changeKeys(moveColumn(keys, key, delta));
    const reorderColumns = (from, to) => changeKeys(reorderColumn(keys, from, to));
    const filterColumn = key => setFilterRequest(r => ({ key, n: (r?.n ?? 0) + 1 })); // форма фильтра получает колонку
    const hideColumn = key => { if (keys.length > 1) changeKeys(toggleColumn(keys, key)); };
    const setColumnAggregate = (key, fn) => {
        const next = withColumnAggregate(columnAggs, key, fn, layout.aggregate);
        setColumnAggs(next);
        saveColumnAggregates(source, next);
    };
    // «Итоги для всех» задаёт общую функцию и убирает отдельные настройки колонок
    const setAllAggregates = fn => {
        updateLayout(l => ({ ...l, aggregate: fn }));
        setColumnAggs({});
        saveColumnAggregates(source, {});
    };
    const errorMessages = Object.values(cellErrors);

    return (
        <div className={`tbl-view tbl-density-${density}${fullscreen ? " is-fullscreen" : ""}`}>
            <ViewsBar
                views={views} activeKey={activeViewKey} dirty={viewDirty} busy={viewBusy} onSelect={selectView}
                onSaveAs={() => setDialog("save-view")} onRename={() => setDialog("rename-view")}
                onUpdate={updateActiveView} onDelete={removeActiveView}
                onCopy={() => { setCopyOf(activeView); setDialog("copy-view"); }} onToggleDefault={toggleDefault}
            />
            {viewNotice && (
                <div className="tbl-hint tbl-view-notice">
                    {viewNotice} <button type="button" className="btn btn-ghost btn-sm" onClick={() => setViewNotice(null)}>Понятно</button>
                </div>
            )}
            <div className="tbl-actions tbl-screenbar">
                {mode === MODES.table && (
                    <form
                        className="tbl-actions"
                        onSubmit={e => {
                            e.preventDefault();
                            const found = rowPosition(gotoText, data.total, PAGE_SIZE);
                            if (!found) { setActionError(`Строки с номером «${gotoText}» нет: всего ${data.total}`); return; }
                            setActionError(null);
                            setPage(found.page);
                            setJump(j => ({ ...found, n: (j?.n ?? 0) + 1 }));
                        }}
                    >
                        <input
                            ref={gotoRef} className="form-input tbl-goto" inputMode="numeric" value={gotoText} placeholder="№ по порядку"
                            aria-label="Перейти к строке по порядковому номеру" onChange={e => setGotoText(e.target.value)}
                        />
                        <button type="submit" className="btn btn-ghost btn-sm">Перейти</button>
                    </form>
                )}
                <select className="form-input tbl-group-op" aria-label="Плотность строк" value={density} onChange={e => { setDensity(e.target.value); saveDensity(e.target.value); }}>
                    {Object.entries(DENSITIES).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </select>
                <button type="button" className="btn btn-ghost btn-sm" aria-pressed={fullscreen} title="Alt + F" onClick={() => setFullscreen(f => !f)}>
                    {fullscreen ? "Свернуть" : "Во весь экран"}
                </button>
                <button type="button" className="btn btn-ghost btn-sm" aria-expanded={showKeys} onClick={() => setShowKeys(v => !v)}>Клавиши</button>
            </div>
            {showKeys && (
                <ul className="tbl-keys">
                    {HOTKEYS.map(([keysText, action]) => <li key={keysText}><kbd>{keysText}</kbd> — {action}</li>)}
                </ul>
            )}
            <div className="tbl-toolbar">
                {mode !== MODES.report && (
                    <input
                        ref={searchRef} type="search" className="form-input tbl-search" placeholder="Поиск по таблице" aria-label="Поиск по таблице"
                        maxLength={100} value={search} onChange={e => setSearch(e.target.value)}
                    />
                )}
                <FilterBar columns={meta.columns} filters={filters} onChange={changeFilters} onClear={clearFilters} focusRequest={filterRequest} />
                {canManage && fieldsEntity && (
                    <div className="tbl-actions">
                        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setDialog("fields")}>Свои поля</button>
                    </div>
                )}
                {isUserTable && mode === MODES.table && (
                    <div className="tbl-actions">
                        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setDialog("duplicates")}>Дубликаты</button>
                    </div>
                )}
                {isUserTable && userTable && (
                    <div className="tbl-actions">
                        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setDialog("manage")}>Управление</button>
                    </div>
                )}
                {(source === "clients" || source === "deals") && mode === MODES.table && onTableCreated && (
                    <div className="tbl-actions">
                        <button type="button" className="btn btn-ghost btn-sm" disabled={!data.total} onClick={() => setDialog("selection")}>Таблица из выборки</button>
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
                        <button type="button" className={`btn btn-sm ${mode === MODES.groups ? "btn-primary" : "btn-ghost"}`} aria-pressed={mode === MODES.groups} onClick={() => switchMode(MODES.groups)}>Группы</button>
                    </div>
                    {mode === MODES.table && canExport({ source, canManage }) && (
                        <>
                            <button type="button" className="btn btn-ghost btn-sm" disabled={exporting} onClick={() => exportTable("csv")}>{exporting ? "Готовлю…" : "Выгрузить CSV"}</button>
                            <button type="button" className="btn btn-ghost btn-sm" disabled={exporting} onClick={() => exportTable("xlsx")} title="Книга Excel: числа и даты — настоящие числа и даты">Выгрузить XLSX</button>
                        </>
                    )}
                </div>
                {mode === MODES.table && (
                    <div className="tbl-actions" role="group" aria-label="Оформление таблицы">
                        <button
                            type="button" className="btn btn-ghost btn-sm" disabled={!canUndo(history) || historyBusy} onClick={() => applyHistory("undo")}
                            title={canUndo(history) ? `Отменить: ${describeEntry(peek(history, "undo"))} (Ctrl+Z)` : "Нечего отменять"}
                        >↶ Отменить</button>
                        <button
                            type="button" className="btn btn-ghost btn-sm" disabled={!canRedo(history) || historyBusy} onClick={() => applyHistory("redo")}
                            title={canRedo(history) ? `Повторить: ${describeEntry(peek(history, "redo"))} (Ctrl+Y)` : "Нечего повторять"}
                        >↷ Повторить</button>
                        <button
                            type="button" className={`btn btn-sm ${layout.freeze ? "btn-primary" : "btn-ghost"}`} aria-pressed={layout.freeze}
                            title="Первая колонка остаётся на месте при прокрутке вправо"
                            onClick={() => updateLayout(l => ({ ...l, freeze: !l.freeze }))}
                        >Закрепить 1-ю колонку</button>
                        <button type="button" className={`btn btn-sm ${rules.length + shared.rules.length ? "btn-primary" : "btn-ghost"}`} onClick={() => setShowRules(true)}
                            title="Автоматическая заливка ячеек по значению">
                            Условное форматирование{rules.length + shared.rules.length ? ` (${rules.length + shared.rules.length})` : ""}
                        </button>
                        {Object.keys(layout.widths).length > 0 && (
                            <button type="button" className="btn btn-ghost btn-sm" onClick={() => updateLayout(l => ({ ...l, widths: emptyLayout().widths }))}>
                                Сбросить ширину
                            </button>
                        )}
                        {totals && (
                            <label className="tbl-aggregate" title="Одна функция итога для всех числовых колонок; у отдельной колонки её можно изменить в итоговой строке">
                                Итоги для всех:{" "}
                                <select value={layout.aggregate} onChange={e => setAllAggregates(e.target.value)}>
                                    {AGGREGATES.map(a => <option key={a.key} value={a.key}>{a.label}</option>)}
                                </select>
                            </label>
                        )}
                    </div>
                )}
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
            {warnings.length > 0 && (
                <div className="alert" role="status">
                    Сохранено с предупреждением: {warnings.slice(0, 5).join("; ")}{" "}
                    <button type="button" className="btn btn-ghost btn-sm" onClick={() => setWarnings([])}>Скрыть</button>
                </div>
            )}
            {actionError && (
                <div className="alert tbl-cell-alert" role="alert">
                    <span>{actionError}</span>
                    <button type="button" className="btn btn-ghost btn-sm" onClick={() => setActionError(null)}>Закрыть</button>
                </div>
            )}
            {isUserTable && userTable && !canEditRows && <div className="tbl-hint">Эта таблица открыта только для чтения.</div>}

            {mode === MODES.groups && (
                <GroupsView
                    token={token} source={source} meta={meta} columns={columns} keys={keys} filters={filters} sort={sort}
                    search={searchQuery} refreshKey={`${reloadKey}:${reportKey}`} grouping={grouping} onGroupingChange={setGrouping}
                />
            )}

            {mode === MODES.report && (
                <ReportView token={token} source={source} meta={meta} filters={filters} canManage={canManage} refreshKey={reportKey} />
            )}

            {mode === MODES.table && (data.items.length === 0 && !loading && !error ? (
                <div className="empty-state">
                    <div className="empty-icon">📋</div>
                    <p>{countConditions(filters) || searchQuery ? "По этим условиям строк нет." : "В таблице пока нет строк."}</p>
                </div>
            ) : (
                <DataGrid
                    columns={columns} items={data.items} sort={sort} onSort={changeSort} loading={loading}
                    editable={editable} onEdit={handleEdit} onPickRelation={(row, column) => setPicking({ row, column })}
                    onShowLinks={isUserTable ? row => setLinksRow(row._id) : undefined}
                    onShowDiscussion={isUserTable ? row => setTalkRow(row._id) : undefined} cellErrors={cellErrors} pending={pending} users={users} usersById={usersById}
                    onEditingChange={handleEditingChange}
                    onOpenRow={source === "tasks" && onOpenTask && keys.includes("title") ? row => onOpenTask(row.title) : undefined}
                    onDeleteRow={isUserTable && actions.deleteRows ? removeRow : undefined}
                    onDuplicateRow={isUserTable && actions.addRow && actions.deleteRows ? copyRow : undefined}
                    onPasteText={(rect, text) => startBulk(rect, parseClipboard(text))}
                    onClearRange={rect => startBulk(rect, clearMatrix(rect), "очистка диапазона")}
                    onFillDown={rect => startBulk(rect, fillDownMatrix({ columns, items: data.items, rect }), "заполнение вниз")}
                    jump={jump && jump.page === data.page ? jump : null}
                    onUndo={() => applyHistory("undo")} onRedo={() => applyHistory("redo")} rules={[...rules, ...shared.rules]}
                    layout={layout} onResizeColumn={resizeColumn} onResetWidth={resetWidth}
                    totals={totals} aggregate={layout.aggregate} columnAggs={columnAggs} onSetColumnAggregate={setColumnAggregate}
                    onSetSort={setSortFor} onHideColumn={hideColumn} onMoveColumn={moveColumnBy} onReorderColumns={reorderColumns} onFilterColumn={filterColumn} onShowHistory={(rowId, key) => setHistoryCell({ rowId, key })} onToggleFreeze={() => updateLayout(l => ({ ...l, freeze: !l.freeze }))}
                    fills={data.fills ?? {}}
                    canFill={isUserTable ? canEditRows : canManage} onFill={paintCells}
                />
            ))}

            {mode === MODES.table && (
                <div className="tbl-foot">
                    <span className="tbl-total">Строк: {data.total}</span>
                    <Pagination page={page} totalPages={data.pages} onPage={setPage} />
                </div>
            )}

            {historyCell && columns.some(c => c.key === historyCell.key) && (
                <CellHistoryModal
                    token={token} source={source} rowId={historyCell.rowId} column={columns.find(c => c.key === historyCell.key)}
                    onClose={() => setHistoryCell(null)}
                />
            )}
            {showRules && (
                <RulesModal
                    columns={meta.columns} rules={rules} onClose={() => setShowRules(false)}
                    onChange={next => { setRules(next); saveRules(source, next); }}
                    shared={shared.rules} canShare={shared.can_edit} onShare={saveShared} items={data.items} fills={data.fills}
                />
            )}
            {rowForm && (
                <RowFormModal title={rowForm.title} fields={rowForm.fields} onClose={() => setRowForm(null)} onSubmit={async values => rowAdded(await rowForm.create(values))} />
            )}
            {dialog === "duplicates" && (
                <DuplicatesModal
                    token={token} tableId={tableId} columns={meta.columns} onClose={() => setDialog(null)}
                    onShow={ids => { setSearch(""); setSearchQuery(""); setFilters([{ field: "id", op: "in", value: ids }]); setPage(1); }}
                />
            )}
            {pastePlan && (
                <PasteDialog
                    token={token} source={source} plan={pastePlan} columns={columns}
                    onErrors={markPasteErrors} onClose={closePaste} onDone={pasteDone}
                />
            )}
            {(dialog === "save-view" || dialog === "rename-view" || dialog === "copy-view") && (
                <SaveViewModal
                    token={token} mode={dialog === "rename-view" ? "rename" : "create"} source={source}
                    // копия берёт то, что сохранено в виде, а не несохранённые правки на экране
                    definition={dialog === "copy-view" && copyOf
                        ? { columns: copyOf.columns, filters: copyOf.filters, sort: copyOf.sort, layout: copyOf.layout ?? null }
                        : current()}
                    initialName={dialog === "copy-view" && copyOf ? `${copyOf.name} (копия)`.slice(0, 100) : ""}
                    view={dialog === "rename-view" ? activeView : null}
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
            {picking && (
                <RelationPicker
                    token={token} tableId={tableId} column={picking.column} ids={picking.row[picking.column.key]}
                    names={picking.row[`${picking.column.key}_name`]}
                    multiple={Boolean(userTable?.columns.find(c => `c${c.id}` === picking.column.key)?.config?.multiple)}
                    onSave={ids => handleEdit(picking.row, picking.column, ids)} onClose={() => setPicking(null)}
                />
            )}
            {talkRow !== null && <RowDiscussionModal token={token} tableId={tableId} rowId={talkRow} onClose={() => setTalkRow(null)} />}
            {linksRow !== null && <LinksModal token={token} tableId={tableId} rowId={linksRow} onOpen={onOpenRecord} onClose={() => setLinksRow(null)} />}
            {dialog === "manage" && userTable && (
                <ManageTableModal
                    token={token} table={userTable} onClose={() => setDialog(null)}
                    onChanged={async () => { refreshAll(); await onSourcesChanged?.(); }} onCopied={async created => { await onTableCreated?.(created); }}
                />
            )}
            {dialog === "selection" && (
                <SelectionModal
                    token={token} source={source} total={data.total} filters={filters} search={searchQuery} columns={keys}
                    onClose={() => setDialog(null)} onCreated={async created => { await onTableCreated?.(created); }}
                />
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
