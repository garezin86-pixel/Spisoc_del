import { useEffect, useRef, useState } from "react";
import { MAX_CONDITIONS, MAX_DEPTH, addCondition, addGroup, asGroup, countConditions, isGroup, removeNode, setGroupOp } from "./filterTree";
import { describeFilter, filterableColumns, isListOp, makeFilter, opLabel, opNeedsValue, opsFor, parseFilterValue } from "./tableLogic";

// Панель фильтров: «колонка · условие · значение» + дерево активных условий. В группе выполняются все условия или любое;
// группы вкладываются друг в друга. Набор условий и допустимые значения берутся из /meta (ops, options), поэтому
// неверное условие собрать нельзя; значение дополнительно проверяется (parseFilterValue) — то же проверит и сервер.
// `focusRequest` — { key, n } из меню колонки: подставить колонку в форму и поставить курсор в поле значения.

/** Группа по пути или null, если её уже нет. */
const groupAt = (spec, path) => path.reduce((group, i) => (isGroup(group?.items[i]) ? group.items[i] : null), asGroup(spec));

function FilterGroup({ group, path, columns, target, onTarget, onChange, spec }) {
    const depth = path.length + 1;
    const active = path.join(".") === target.join(".");
    return (
        <div className={`tbl-group${path.length ? " tbl-group-nested" : ""}${active && path.length ? " tbl-group-active" : ""}`}>
            {(path.length > 0 || group.op === "or" || group.items.length > 1) && (
                <select
                    className="form-input tbl-group-op" aria-label="Как объединять условия" value={group.op}
                    onChange={e => onChange(setGroupOp(spec, path, e.target.value))}
                >
                    <option value="and">все условия</option>
                    <option value="or">любое из условий</option>
                </select>
            )}
            <div className="tbl-chips">
                {group.items.map((item, i) => (isGroup(item) ? (
                    <FilterGroup
                        key={i} group={item} path={[...path, i]} columns={columns} target={target}
                        onTarget={onTarget} onChange={onChange} spec={spec}
                    />
                ) : (
                    <span key={`${item.field}-${i}`} className="meta-chip tbl-chip">
                        {describeFilter(item, columns)}
                        <button
                            type="button" className="tbl-chip-x" aria-label="Убрать условие"
                            onClick={() => { onTarget([]); onChange(removeNode(spec, [...path, i])); }}
                        >✕</button>
                    </span>
                )))}
                {path.length > 0 && !active && (
                    <button type="button" className="btn btn-ghost btn-sm" onClick={() => onTarget(path)}>+ условие сюда</button>
                )}
                {depth < MAX_DEPTH && (
                    <button
                        type="button" className="btn btn-ghost btn-sm"
                        onClick={() => { onTarget([...path, group.items.length]); onChange(addGroup(spec, path)); }}
                    >+ группа</button>
                )}
                {path.length > 0 && (
                    <button
                        type="button" className="btn btn-ghost btn-sm" aria-label="Удалить группу"
                        onClick={() => { onTarget([]); onChange(removeNode(spec, path)); }}
                    >✕ группу</button>
                )}
            </div>
        </div>
    );
}

export function FilterBar({ columns, filters, onChange, onClear, focusRequest = null }) {
    const [wanted, setTarget] = useState([]); // в какую группу добавляет форма
    const target = groupAt(filters, wanted) ? wanted : [];
    const total = countConditions(filters);
    const candidates = filterableColumns(columns);
    const [field, setField] = useState(candidates[0]?.key ?? "");
    const column = candidates.find(c => c.key === field) ?? candidates[0];
    const ops = column ? opsFor(column) : [];
    const [op, setOp] = useState("");
    const currentOp = ops.includes(op) ? op : ops[0] ?? "";
    const [raw, setRaw] = useState("");
    const [error, setError] = useState(null);
    const formRef = useRef(null);

    useEffect(() => {
        if (!focusRequest || !candidates.some(c => c.key === focusRequest.key)) return;
        setField(focusRequest.key);
        setOp("");
        setRaw("");
        setError(null);
        // после перерисовки формы под новую колонку: в первое поле значения (или в выбор условия, если значение не нужно)
        const timer = setTimeout(() => {
            const form = formRef.current;
            if (!form) return;
            form.scrollIntoView?.({ block: "nearest" });
            (form.querySelector('[aria-label="Значение"], [aria-label="Дата"], [aria-label="Дата с"], [aria-label="Значения"] input') ?? form.querySelector('[aria-label="Условие"]'))?.focus();
        }, 0);
        return () => clearTimeout(timer);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [focusRequest?.n]);

    if (!column) return null;

    const reset = () => { setRaw(""); setError(null); };
    const changeField = key => { setField(key); setOp(""); reset(); };
    const changeOp = value => { setOp(value); reset(); };

    const submit = e => {
        e.preventDefault();
        const parsed = parseFilterValue(column, currentOp, raw);
        if (!parsed.ok) { setError(parsed.error); return; }
        if (total >= MAX_CONDITIONS) { setError(`Не больше ${MAX_CONDITIONS} условий`); return; }
        onChange(addCondition(filters, target, makeFilter(column, currentOp, parsed.value)));
        reset();
    };

    const isMulti = isListOp(currentOp) && (column.type === "select" || column.type === "multiselect");
    const selected = Array.isArray(raw) ? raw : [];

    let input = null;
    if (currentOp === "between") {
        input = [0, 1].map(i => (
            <input
                key={i} className="form-input" type="date" aria-label={i ? "Дата по" : "Дата с"} value={selected[i] ?? ""}
                onChange={e => setRaw(i ? [selected[0] ?? "", e.target.value] : [e.target.value, selected[1] ?? ""])}
            />
        ));
    } else if (opNeedsValue(currentOp)) {
        if (column.type === "boolean") {
            input = (
                <select className="form-input" aria-label="Значение" value={raw} onChange={e => setRaw(e.target.value)}>
                    <option value="">— выберите —</option>
                    <option value="true">Да</option>
                    <option value="false">Нет</option>
                </select>
            );
        } else if (isMulti) {
            input = (
                <span className="tbl-multi" role="group" aria-label="Значения">
                    {(column.options ?? []).map(o => (
                        <label key={o} className="cl-check">
                            <input
                                type="checkbox" checked={selected.includes(o)}
                                onChange={() => setRaw(selected.includes(o) ? selected.filter(x => x !== o) : [...selected, o])}
                            />
                            {o}
                        </label>
                    ))}
                </span>
            );
        } else if (column.type === "select") {
            input = (
                <select className="form-input" aria-label="Значение" value={raw} onChange={e => setRaw(e.target.value)}>
                    <option value="">— выберите —</option>
                    {(column.options ?? []).map(o => <option key={o} value={o}>{o}</option>)}
                </select>
            );
        } else if (column.type === "date" || column.type === "datetime") {
            input = <input className="form-input" type="date" aria-label="Дата" value={raw} onChange={e => setRaw(e.target.value)} />;
        } else {
            const numeric = ["number", "user", "client", "deal"].includes(column.type);
            input = (
                <input
                    className="form-input" aria-label="Значение" value={raw} onChange={e => setRaw(e.target.value)}
                    inputMode={numeric ? "decimal" : undefined} maxLength={200}
                    placeholder={isListOp(currentOp) ? "значение, значение, …" : numeric ? "число" : "значение"}
                />
            );
        }
    }

    return (
        <div className="tbl-filters">
            <form ref={formRef} className="tbl-filter-form" onSubmit={submit}>
                <select className="form-input" aria-label="Колонка" value={column.key} onChange={e => changeField(e.target.value)}>
                    {candidates.map(c => <option key={c.key} value={c.key}>{c.label}</option>)}
                </select>
                <select className="form-input" aria-label="Условие" value={currentOp} onChange={e => changeOp(e.target.value)}>
                    {ops.map(o => <option key={o} value={o}>{opLabel(o, column.type)}</option>)}
                </select>
                {input}
                <button type="submit" className="btn btn-ghost btn-sm">+ Фильтр</button>
            </form>
            {error && <div className="tbl-filter-error" role="alert">{error}</div>}
            {target.length > 0 && (
                <div className="tbl-hint">
                    Новое условие добавится в выделенную группу.{" "}
                    <button type="button" className="btn btn-ghost btn-sm" onClick={() => setTarget([])}>В общий список</button>
                </div>
            )}
            {(total > 0 || !Array.isArray(filters)) && (
                <>
                    <FilterGroup group={asGroup(filters)} path={[]} columns={columns} target={target} onTarget={setTarget} onChange={onChange} spec={filters} />
                    <div><button type="button" className="btn btn-ghost btn-sm" onClick={() => { setTarget([]); onClear(); }}>Сбросить всё</button></div>
                </>
            )}
            {total === 0 && Array.isArray(filters) && (
                <div>
                    <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setTarget([0]); onChange(addGroup(filters, [])); }}>+ группа условий</button>
                </div>
            )}
        </div>
    );
}
