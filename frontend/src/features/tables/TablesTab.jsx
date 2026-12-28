import { useCallback, useEffect, useRef, useState } from "react";
import { CreateTableModal } from "./CreateTableModal";
import { FromFileModal } from "./FromFileModal";
import { TableView } from "./TableView";
import { ArchiveModal, TemplateModal } from "./TableSourceModals";
import { groupTables, loadOrder, moveTable, saveOrder } from "./tableList";
import { FLUSH_DELAY_MS, needsSourcesReload } from "./liveSync";
import { listSources } from "./tablesApi";
import { loadLastSource, saveLastSource } from "./tableLogic";
import "./tables.css";

const USER_TABLE_PREFIX = "uct_";

// Раздел «Таблицы»: слева список источников (клиенты, сделки, оборудование, свои таблицы), справа выбранная таблица.
// bus — шина событий `rows_changed`: список таблиц обновляется, когда таблицу создали, удалили, переименовали или
// изменили доступ; обновление открытой таблицы ведёт сам TableView.
export function TablesTab({ token, canManage = false, bus = null, onOpenTask }) {
    const [sources, setSources] = useState(null);
    const [error, setError] = useState(null);
    const [source, setSource] = useState(() => loadLastSource());
    const [dialog, setDialog] = useState(null); // create | file | template | archive
    const [query, setQuery] = useState("");
    const [focus, setFocus] = useState(null); // переход по связи: { source, id, n }
    const [order, setOrder] = useState(loadOrder);
    const [ordering, setOrdering] = useState(false); // показывать стрелки перемещения

    const requestRef = useRef(0); // ответ устаревшего запроса списка не должен перезаписать свежий
    const timerRef = useRef(null);

    // quiet — повторная загрузка по событию: ошибка не заменяет уже показанный список
    const loadSources = useCallback((quiet = false) => {
        const id = ++requestRef.current;
        return listSources(token)
            .then(list => {
                if (requestRef.current !== id) return;
                setSources(list);
                // сохранённой таблицы может уже не быть (удалена или закрыт доступ) — тогда открываем первую
                setSource(current => (list.some(s => s.key === current) ? current : list[0]?.key ?? null));
            })
            .catch(e => { if (requestRef.current === id && !quiet) setError(e.message); });
    }, [token]);

    useEffect(() => {
        loadSources();
        return () => { requestRef.current += 1; };
    }, [loadSources]);

    useEffect(() => {
        if (!bus) return undefined;
        const unsubscribe = bus.subscribe(event => {
            if (!needsSourcesReload(event)) return;
            clearTimeout(timerRef.current);
            timerRef.current = setTimeout(() => loadSources(true), FLUSH_DELAY_MS);
        });
        return () => { unsubscribe(); clearTimeout(timerRef.current); };
    }, [bus, loadSources]);

    const open = key => { setFocus(null); setSource(key); saveLastSource(key); };

    // Новая таблица: обновляем список и сразу открываем её. Запрос списка уже учтёт её, но на случай гонки с событием
    // выбранную таблицу подставляем явно после ответа.
    const created = async table => {
        const key = `${USER_TABLE_PREFIX}${table.id}`;
        await loadSources(true);
        open(key);
    };

    if (error) return <div className="alert" role="alert">{error}</div>;
    if (!sources) return <div className="tbl-status">Загрузка…</div>;

    const own = sources.filter(s => !s.key.startsWith(USER_TABLE_PREFIX));
    const mine = sources.filter(s => s.key.startsWith(USER_TABLE_PREFIX));
    const current = sources.find(s => s.key === source);

    const move = (key, delta) => {
        const next = moveTable(mine, order, key, delta);
        setOrder(next);
        saveOrder(next);
    };
    const item = s => (
        <li key={s.key}>
            <button
                type="button" className={`tbl-source${s.key === source ? " is-active" : ""}`}
                aria-current={s.key === source ? "page" : undefined} onClick={() => open(s.key)}
            >
                {s.label}
            </button>
            {ordering && s.key.startsWith(USER_TABLE_PREFIX) && (
                <span className="tbl-source-move">
                    <button type="button" className="btn btn-ghost btn-sm" aria-label={`Выше: ${s.label}`} onClick={() => move(s.key, -1)}>↑</button>
                    <button type="button" className="btn btn-ghost btn-sm" aria-label={`Ниже: ${s.label}`} onClick={() => move(s.key, 1)}>↓</button>
                </span>
            )}
        </li>
    );

    return (
        <div className="cl-page">
            <div className="cl-head">
                <div>
                    <h1 className="cl-title">Таблицы</h1>
                    <div className="cl-sub">Данные CRM и ваши таблицы в одном виде: фильтры, сортировка, выбор колонок.</div>
                </div>
                <div className="tbl-head-actions">
                    <button type="button" className="btn btn-primary btn-sm" onClick={() => setDialog("create")}>+ Новая таблица</button>
                    <button type="button" className="btn btn-ghost btn-sm" onClick={() => setDialog("file")}>Из файла</button>
                    <button type="button" className="btn btn-ghost btn-sm" onClick={() => setDialog("template")}>Из шаблона</button>
                    <button type="button" className="btn btn-ghost btn-sm" onClick={() => setDialog("archive")}>Архив</button>
                </div>
            </div>
            <div className="tbl-layout">
                <nav className="tbl-sources" aria-label="Источники таблиц">
                    <ul>{own.map(item)}</ul>
                    {mine.length > 0 && <div className="tbl-sources-title">Мои таблицы</div>}
                    {mine.length > 1 && (
                        <div className="tbl-actions">
                            <input type="search" className="form-input tbl-source-search" placeholder="Найти таблицу" aria-label="Найти таблицу" value={query} onChange={e => setQuery(e.target.value)} />
                            <button type="button" className={`btn btn-sm ${ordering ? "btn-primary" : "btn-ghost"}`} aria-pressed={ordering} title="Изменить порядок" onClick={() => setOrdering(v => !v)}>⇅</button>
                        </div>
                    )}
                    {groupTables(mine, order, query).map(group => (
                        <div key={group.folder}>
                            {group.folder && <div className="tbl-sources-folder">📁 {group.folder}</div>}
                            <ul>{group.items.map(item)}</ul>
                        </div>
                    ))}
                </nav>
                <section className="tbl-main" aria-label={current?.label ?? "Таблица"}>
                    {current ? <TableView
                        key={focus?.source === current.key ? `${current.key}:${focus.n}` : current.key} token={token} source={current.key} canManage={canManage} bus={bus}
                        onOpenTask={onOpenTask}
                        initialFilters={focus?.source === current.key ? [{ field: "id", op: "eq", value: focus.id }] : undefined}
                        onOpenRecord={(tableId, rowId) => {
                            const source = `${USER_TABLE_PREFIX}${tableId}`;
                            setFocus(f => ({ source, id: rowId, n: (f?.n ?? 0) + 1 }));
                            setSource(source);
                            saveLastSource(source);
                        }}
                        onSourcesChanged={() => loadSources(true)} onTableDeleted={() => loadSources(true)} onTableCreated={created}
                    /> : <div className="empty-state"><p>Нет доступных таблиц.</p></div>}
                </section>
            </div>
            {dialog === "create" && <CreateTableModal token={token} onClose={() => setDialog(null)} onCreated={created} />}
            {dialog === "file" && <FromFileModal token={token} onClose={() => setDialog(null)} onCreated={created} />}
            {dialog === "template" && <TemplateModal token={token} onClose={() => setDialog(null)} onCreated={created} />}
            {dialog === "archive" && <ArchiveModal token={token} onClose={() => setDialog(null)} onRestored={() => loadSources(true)} />}
        </div>
    );
}
