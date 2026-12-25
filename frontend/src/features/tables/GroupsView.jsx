import { useEffect, useState } from "react";
import { DataGrid } from "./DataGrid";
import { AGGREGATES, BUCKETS, MAX_LEVELS, aggregateTexts, groupByParam, groupableColumns, isDateColumn } from "./grouping";
import { getGroupRows, getGroups } from "./tablesApi";

// Режим «Группы»: дерево с подгрузкой по раскрытию. Строки внутри группы только для чтения — правка в режиме «Таблица».

function useLoad(load, key) {
    const [state, setState] = useState({ data: null, error: null });
    useEffect(() => {
        let cancelled = false;
        load()
            .then(data => { if (!cancelled) setState({ data, error: null }); })
            .catch(e => { if (!cancelled) setState({ data: null, error: e.message }); });
        return () => { cancelled = true; };
    }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
    return state;
}

function Pager({ page, pages, onPage }) {
    if (pages <= 1) return null;
    return (
        <div className="tbl-actions">
            <button type="button" className="btn btn-ghost btn-sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>←</button>
            <span className="tbl-hint">{page} из {pages}</span>
            <button type="button" className="btn btn-ghost btn-sm" disabled={page >= pages} onClick={() => onPage(page + 1)}>→</button>
        </div>
    );
}

function GroupRows({ query, path }) {
    const [page, setPage] = useState(1);
    const { data, error } = useLoad(() => getGroupRows(query.token, query.source, { ...query.params, path, page }), `${query.key}|${JSON.stringify(path)}|${page}`);
    if (error) return <div className="alert" role="alert">{error}</div>;
    if (!data) return <div className="tbl-hint">Загрузка…</div>;
    return (
        <>
            <DataGrid columns={query.columns} items={data.items} sort={[]} onSort={() => {}} loading={false} />
            <Pager page={page} pages={data.pages} onPage={setPage} />
        </>
    );
}

function Group({ query, group, path, depth }) {
    const [open, setOpen] = useState(false);
    const own = [...path, group.key];
    return (
        <li>
            <button type="button" className="btn btn-ghost btn-sm tbl-group-head" aria-expanded={open} onClick={() => setOpen(o => !o)}>
                {open ? "▾" : "▸"} <strong>{group.label ?? "не заполнено"}</strong>
                <span className="tbl-hint"> · строк: {group.count}</span>
                {aggregateTexts(group, query.fn, query.allColumns).map(text => <span key={text} className="tbl-hint"> · {text}</span>)}
            </button>
            {open && (
                <div className="tbl-group-body">
                    {depth < query.depth ? <GroupLevel query={query} path={own} depth={depth + 1} /> : <GroupRows query={query} path={own} />}
                </div>
            )}
        </li>
    );
}

function GroupLevel({ query, path, depth }) {
    const [page, setPage] = useState(1);
    const { data, error } = useLoad(() => getGroups(query.token, query.source, { ...query.params, path, page }), `${query.key}|${JSON.stringify(path)}|${page}`);
    if (error) return <div className="alert" role="alert">{error}</div>;
    if (!data) return <div className="tbl-hint">Загрузка…</div>;
    return (
        <>
            {depth === 1 && (
                <div className="tbl-hint">
                    <strong>Итого</strong>: строк {data.total.count}, групп {data.total_groups}
                    {aggregateTexts(data.total, query.fn, query.allColumns).map(text => <span key={text}> · {text}</span>)}
                </div>
            )}
            <ul className="tbl-group-list">
                {data.items.map(group => <Group key={JSON.stringify([group.key, group.label])} query={query} group={group} path={path} depth={depth} />)}
            </ul>
            <Pager page={page} pages={data.pages} onPage={setPage} />
        </>
    );
}

export function GroupsView({ token, source, meta, columns, keys, filters, sort, search, refreshKey, grouping, onGroupingChange }) {
    const available = groupableColumns(meta.columns);
    // выбор уровней живёт в таблице: его сохраняет и восстанавливает вид
    const levels = grouping.levels.length ? grouping.levels : [{ key: available[0]?.key ?? "", bucket: "month" }];
    const { fn } = grouping;
    const setLevels = update => onGroupingChange({ levels: update(levels), fn });
    const setFn = value => onGroupingChange({ levels, fn: value });
    const groupBy = groupByParam(levels, available);
    const change = (i, patch) => setLevels(list => list.map((level, n) => (n === i ? { ...level, ...patch } : level)));
    // смена любого условия пересоздаёт дерево: раскрытые группы могли исчезнуть
    const key = JSON.stringify([source, groupBy, keys, filters, sort, search, refreshKey]);
    const query = {
        token, source, key, fn, columns, allColumns: meta.columns, depth: groupBy.split(",").length,
        params: { groupBy, columns: keys, filters, sort, search },
    };

    if (!available.length) return <div className="tbl-hint">В этой таблице нет колонок для группировки.</div>;
    return (
        <div className="tbl-groups">
            <div className="tbl-rule-row">
                {levels.map((level, i) => (
                    <span key={i} className="tbl-actions">
                        <select className="form-input tbl-group-op" aria-label={`Уровень группировки ${i + 1}`} value={level.key} onChange={e => change(i, { key: e.target.value })}>
                            {available.map(c => <option key={c.key} value={c.key}>{c.label}</option>)}
                        </select>
                        {isDateColumn(available.find(c => c.key === level.key)) && (
                            <select className="form-input tbl-group-op" aria-label={`Период уровня ${i + 1}`} value={level.bucket} onChange={e => change(i, { bucket: e.target.value })}>
                                {Object.entries(BUCKETS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                            </select>
                        )}
                        {i > 0 && <button type="button" className="btn btn-ghost btn-sm" aria-label={`Убрать уровень ${i + 1}`} onClick={() => setLevels(l => l.filter((_, n) => n !== i))}>✕</button>}
                    </span>
                ))}
                {levels.length < Math.min(MAX_LEVELS, available.length) && (
                    <button
                        type="button" className="btn btn-ghost btn-sm"
                        onClick={() => setLevels(l => [...l, { key: available.find(c => !l.some(x => x.key === c.key)).key, bucket: "month" }])}
                    >+ уровень</button>
                )}
                <label className="tbl-hint">
                    Показывать{" "}
                    <select className="form-input tbl-group-op" value={fn} onChange={e => setFn(e.target.value)}>
                        {Object.entries(AGGREGATES).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                    </select>
                </label>
            </div>
            <GroupLevel key={key} query={query} path={[]} depth={1} />
        </div>
    );
}
