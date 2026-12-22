import { useEffect, useRef, useState } from "react";
import { describeFilter, filterableColumns, makeFilter, opLabel, opNeedsValue, opsFor, parseFilterValue } from "./tableLogic";

// Панель фильтров: «колонка · условие · значение» + чипы активных условий. Условия объединяются через «И».
// Набор условий и допустимые значения берутся из /meta (ops, options), поэтому неверное условие собрать нельзя;
// значение дополнительно проверяется (parseFilterValue) — то же проверит и сервер.
// `focusRequest` — { key, n } из меню колонки: подставить колонку в форму и поставить курсор в поле значения.
export function FilterBar({ columns, filters, onAdd, onRemove, onClear, focusRequest = null }) {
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
            (form.querySelector('[aria-label="Значение"], [aria-label="Дата"], [aria-label="Значения"] input') ?? form.querySelector('[aria-label="Условие"]'))?.focus();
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
        onAdd(makeFilter(column, currentOp, parsed.value));
        reset();
    };

    const isMulti = currentOp === "in" && column.type === "select";
    const selected = Array.isArray(raw) ? raw : [];

    let input = null;
    if (opNeedsValue(currentOp)) {
        if (column.type === "boolean") {
            input = (
                <select className="form-input" aria-label="Значение" value={raw} onChange={e => setRaw(e.target.value)}>
                    <option value="">— выберите —</option>
                    <option value="true">Да</option>
                    <option value="false">Нет</option>
                </select>
            );
        } else if (column.type === "select" && isMulti) {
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
                    placeholder={currentOp === "in" ? "значение, значение, …" : numeric ? "число" : "значение"}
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
            {filters.length > 0 && (
                <div className="tbl-chips">
                    {filters.map((f, i) => (
                        <span key={`${f.field}-${i}`} className="meta-chip tbl-chip">
                            {describeFilter(f, columns)}
                            <button type="button" className="tbl-chip-x" aria-label="Убрать условие" onClick={() => onRemove(i)}>✕</button>
                        </span>
                    ))}
                    <button type="button" className="btn btn-ghost btn-sm" onClick={onClear}>Сбросить всё</button>
                </div>
            )}
        </div>
    );
}
