import { useEffect, useState } from "react";
import { addUserColumn, getUserTable, listAllUserTables } from "./tablesApi";

export const LOOKUP_FUNCTIONS = { value: "Значение", count: "Количество", sum: "Сумма", avg: "Среднее", min: "Минимум", max: "Максимум" };
const LABEL_TYPES = ["text", "long_text", "email", "phone", "url", "select"];
const NUMBER_TYPES = ["number", "money", "percent"];

/** Какие колонки целевой таблицы подходят функции. */
export function lookupTargets(columns, fn, multiple) {
    if (fn === "count") return [];
    const allowed = fn === "value" ? [...LABEL_TYPES, ...(multiple ? [] : [...NUMBER_TYPES, "date"])] : NUMBER_TYPES;
    return columns.filter(c => allowed.includes(c.data_type));
}

// Новая колонка «Связь» или «Из связанной записи».
export function AddRelationColumn({ token, table, columns, disabled, onAdded }) {
    const relations = columns.filter(c => c.data_type === "relation");
    const [kind, setKind] = useState("relation");
    const [name, setName] = useState("");
    const [tables, setTables] = useState([]);
    const [targetId, setTargetId] = useState("");
    const [multiple, setMultiple] = useState(false);
    const [labelId, setLabelId] = useState("");
    const [relationId, setRelationId] = useState("");
    const [fn, setFn] = useState("count");
    const [sourceId, setSourceId] = useState("");
    const [targetColumns, setTargetColumns] = useState([]);
    const [error, setError] = useState(null);
    const [busy, setBusy] = useState(false);

    useEffect(() => {
        let cancelled = false;
        listAllUserTables(token).then(list => { if (!cancelled) setTables(list.filter(t => !t.archived)); }).catch(() => {});
        return () => { cancelled = true; };
    }, [token]);

    const relation = relations.find(c => String(c.id) === relationId);
    const watched = kind === "relation" ? targetId : relation?.config?.table_id;
    useEffect(() => {
        let cancelled = false;
        setTargetColumns([]);
        if (watched) getUserTable(token, watched).then(t => { if (!cancelled) setTargetColumns(t.columns); }).catch(e => { if (!cancelled) setError(e.message); });
        return () => { cancelled = true; };
    }, [token, watched]);

    const sources = lookupTargets(targetColumns, fn, relation?.config?.multiple);
    const ready = name.trim() && (kind === "relation" ? targetId : relationId && (fn === "count" || sourceId));
    const add = async () => {
        setBusy(true);
        setError(null);
        try {
            const body = kind === "relation"
                ? { name, data_type: "relation", relation: { table_id: Number(targetId), multiple, label_column_id: labelId ? Number(labelId) : null } }
                : { name, data_type: "lookup", lookup: { relation_column_id: Number(relationId), function: fn, target_column_id: fn === "count" ? null : Number(sourceId) } };
            await addUserColumn(token, table.id, body);
            setName("");
            await onAdded();
        } catch (e) {
            setError(e.message);
        } finally {
            setBusy(false);
        }
    };
    const pick = (value, set, options, label) => (
        <select className="form-input tbl-group-op" aria-label={label} value={value} onChange={e => set(e.target.value)}>
            <option value="">{label}…</option>
            {options.map(o => <option key={o.id} value={o.id}>{o.name}</option>)}
        </select>
    );

    return (
        <div>
            <div className="form-label" style={{ marginTop: 14 }}>Связь с другой таблицей</div>
            {error && <div className="alert" role="alert">{error}</div>}
            <div className="tbl-rule-row">
                <select className="form-input tbl-group-op" aria-label="Вид колонки" value={kind} onChange={e => setKind(e.target.value)}>
                    <option value="relation">Связь</option>
                    <option value="lookup" disabled={!relations.length}>Из связанной записи</option>
                </select>
                <input className="form-input" placeholder="Название колонки" aria-label="Название колонки-связи" maxLength={100} value={name} onChange={e => setName(e.target.value)} />
                {kind === "relation" ? (
                    <>
                        {pick(targetId, v => { setTargetId(v); setLabelId(""); }, tables, "Таблица")}
                        {targetId && pick(labelId, setLabelId, targetColumns.filter(c => LABEL_TYPES.includes(c.data_type)), "Название записи — колонка")}
                        <label className="tbl-hint"><input type="checkbox" checked={multiple} onChange={e => setMultiple(e.target.checked)} /> несколько записей</label>
                    </>
                ) : (
                    <>
                        {pick(relationId, v => { setRelationId(v); setSourceId(""); }, relations, "По какой связи")}
                        <select className="form-input tbl-group-op" aria-label="Что взять" value={fn} onChange={e => { setFn(e.target.value); setSourceId(""); }}>
                            {Object.entries(LOOKUP_FUNCTIONS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                        </select>
                        {fn !== "count" && pick(sourceId, setSourceId, sources, "Колонка связанной таблицы")}
                    </>
                )}
                <button type="button" className="btn btn-ghost btn-sm" disabled={disabled || busy || !ready} onClick={add}>Добавить связь</button>
            </div>
        </div>
    );
}
