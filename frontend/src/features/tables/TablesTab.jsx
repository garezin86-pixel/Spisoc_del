import { useEffect, useState } from "react";
import { TableView } from "./TableView";
import { listSources } from "./tablesApi";
import { loadLastSource, saveLastSource } from "./tableLogic";
import "./tables.css";

const USER_TABLE_PREFIX = "uct_";

// Раздел «Таблицы»: слева список источников (клиенты, сделки, оборудование, свои таблицы), справа выбранная таблица.
export function TablesTab({ token, canManage = false }) {
    const [sources, setSources] = useState(null);
    const [error, setError] = useState(null);
    const [source, setSource] = useState(() => loadLastSource());

    useEffect(() => {
        let cancelled = false;
        listSources(token)
            .then(list => {
                if (cancelled) return;
                setSources(list);
                // сохранённой таблицы может уже не быть (удалена или закрыт доступ) — тогда открываем первую
                setSource(current => (list.some(s => s.key === current) ? current : list[0]?.key ?? null));
            })
            .catch(e => { if (!cancelled) setError(e.message); });
        return () => { cancelled = true; };
    }, [token]);

    const open = key => { setSource(key); saveLastSource(key); };

    if (error) return <div className="alert" role="alert">{error}</div>;
    if (!sources) return <div className="tbl-status">Загрузка…</div>;

    const own = sources.filter(s => !s.key.startsWith(USER_TABLE_PREFIX));
    const mine = sources.filter(s => s.key.startsWith(USER_TABLE_PREFIX));
    const current = sources.find(s => s.key === source);

    const item = s => (
        <li key={s.key}>
            <button
                type="button" className={`tbl-source${s.key === source ? " is-active" : ""}`}
                aria-current={s.key === source ? "page" : undefined} onClick={() => open(s.key)}
            >
                {s.label}
            </button>
        </li>
    );

    return (
        <div className="cl-page">
            <div className="cl-head">
                <div>
                    <h1 className="cl-title">Таблицы</h1>
                    <div className="cl-sub">Данные CRM и ваши таблицы в одном виде: фильтры, сортировка, выбор колонок.</div>
                </div>
            </div>
            <div className="tbl-layout">
                <nav className="tbl-sources" aria-label="Источники таблиц">
                    <ul>{own.map(item)}</ul>
                    {mine.length > 0 && <div className="tbl-sources-title">Мои таблицы</div>}
                    {mine.length > 0 && <ul>{mine.map(item)}</ul>}
                </nav>
                <section className="tbl-main" aria-label={current?.label ?? "Таблица"}>
                    {current ? <TableView key={current.key} token={token} source={current.key} canManage={canManage} /> : <div className="empty-state"><p>Нет доступных таблиц.</p></div>}
                </section>
            </div>
        </div>
    );
}
