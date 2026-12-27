import { useState } from "react";
import { Modal } from "../../components/Modal";
import { MAX_RULES, describeRule, ruleCoverage, findOp, normalizeRule, opsFor } from "./conditional";
import { FILL_PALETTE, fillClass } from "./layout";

// Окно «Условное форматирование»: правила «если значение такое, закрасить ячейку». Для колонки действует первое
// подходящее правило сверху вниз; цвет, поставленный вручную, всегда сильнее правила. Правила хранятся в браузере.
export function RulesModal({ columns, rules, onChange, onClose, shared = [], canShare = false, onShare, items = [], fills = {} }) {
    const first = columns[0];
    const [form, setForm] = useState({ column: first?.key ?? "", op: first ? opsFor(first.type)[0].key : "", value: "", value2: "", color: "red", textColor: "", bold: false, target: "cell" });
    const [editing, setEditing] = useState(null); // { id, shared } — изменяемое правило
    const [error, setError] = useState(null);

    const column = columns.find(c => c.key === form.column);
    const op = column ? findOp(column.type, form.op) : null;
    const set = patch => { setForm(f => ({ ...f, ...patch })); setError(null); };
    const chooseColumn = key => {
        const next = columns.find(c => c.key === key);
        set({ column: key, op: opsFor(next.type)[0].key, value: "", value2: "" });
    };

    const add = e => {
        e.preventDefault();
        if (!editing && rules.length >= MAX_RULES) { setError(`Не больше ${MAX_RULES} правил`); return; }
        const result = normalizeRule(editing ? { ...form, id: editing.id } : form, columns);
        if (!result.ok) { setError(result.error); return; }
        const replace = list => list.map(r => (r.id === editing.id ? result.rule : r)); // место в порядке сохраняется
        if (editing?.shared) {
            saveShared(replace(shared)).then(ok => { if (ok) setEditing(null); });
            return;
        }
        onChange(editing ? replace(rules) : [...rules, result.rule]);
        setEditing(null);
        setForm(f => ({ ...f, value: "", value2: "" }));
    };
    const coverage = rule => {
        const got = ruleCoverage(rule, columns, items, fills);
        if (!got) return null;
        return (
            <span className="tbl-hint">
                {" "}· подходит строк на странице: {got.found}
                {got.painted > 0 && `, у ${got.painted} фон закрыт ручной заливкой`}
            </span>
        );
    };
    const edit = (rule, isShared) => {
        setEditing({ id: rule.id, shared: isShared });
        set({
            column: rule.column, op: rule.op, value: String(rule.value ?? ""), value2: String(rule.value2 ?? ""),
            color: rule.color ?? "", textColor: rule.textColor ?? "", bold: Boolean(rule.bold), target: rule.target ?? "cell",
        });
    };
    const moveShared = (index, delta) => {
        const next = [...shared];
        const target = index + delta;
        if (target < 0 || target >= next.length) return;
        [next[index], next[target]] = [next[target], next[index]];
        saveShared(next);
    };
    const remove = id => onChange(rules.filter(r => r.id !== id));
    // Общие правила живут на сервере: список заменяется целиком, личная копия убирается только после успеха
    const [busy, setBusy] = useState(false);
    const saveShared = async next => {
        setBusy(true);
        setError(null);
        try {
            await onShare(next);
            return true;
        } catch (e) {
            setError(e.message);
            return false;
        } finally {
            setBusy(false);
        }
    };
    const share = async rule => {
        if (shared.length >= MAX_RULES) { setError(`Не больше ${MAX_RULES} общих правил`); return; }
        if (await saveShared([...shared, rule])) remove(rule.id);
    };
    const move = (index, delta) => {
        const next = [...rules];
        const target = index + delta;
        if (target < 0 || target >= next.length) return;
        [next[index], next[target]] = [next[target], next[index]];
        onChange(next);
    };

    return (
        <Modal title="Условное форматирование" onClose={onClose} width={620}>
            <p className="tbl-modal-text">
                Ячейки закрашиваются автоматически по значению. Для колонки действует первое подходящее правило сверху вниз.
                Цвет, поставленный вручную, сильнее правила. Личные правила хранятся в этом браузере и действуют раньше общих;
                общие видят все, у кого есть доступ к таблице.
            </p>

            {rules.length === 0 ? (
                <div className="tbl-hint">Правил пока нет.</div>
            ) : (
                <ul className="tbl-rules">
                    {rules.map((rule, i) => (
                        <li key={rule.id} className="tbl-rule">
                            <span className={`tbl-swatch ${fillClass(rule.color)}`} aria-hidden="true" />
                            <span className="tbl-rule-text">{describeRule(rule, columns)}{coverage(rule)}</span>
                            <button type="button" className="btn btn-ghost btn-sm" disabled={i === 0} onClick={() => move(i, -1)} aria-label="Выше">↑</button>
                            <button type="button" className="btn btn-ghost btn-sm" disabled={i === rules.length - 1} onClick={() => move(i, 1)} aria-label="Ниже">↓</button>
                            <button type="button" className="btn btn-ghost btn-sm" onClick={() => edit(rule, false)} aria-label="Изменить правило">✎</button>
                            <button type="button" className="btn btn-ghost btn-sm" onClick={() => remove(rule.id)} aria-label="Удалить правило">✕</button>
                            {canShare && <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={() => share(rule)}>Сделать общим</button>}
                        </li>
                    ))}
                </ul>
            )}

            {shared.length > 0 && (
                <div>
                    <div className="form-label">Общие правила</div>
                    <ul className="tbl-rules">
                        {shared.map((rule, i) => (
                            <li key={rule.id} className="tbl-rule">
                                <span className={`tbl-swatch ${fillClass(rule.color)}`} aria-hidden="true" />
                                <span className="tbl-rule-text">{describeRule(rule, columns)}{coverage(rule)}</span>
                                {canShare && (
                                    <>
                                        <button type="button" className="btn btn-ghost btn-sm" disabled={busy || i === 0} onClick={() => moveShared(i, -1)} aria-label="Общее правило выше">↑</button>
                                        <button type="button" className="btn btn-ghost btn-sm" disabled={busy || i === shared.length - 1} onClick={() => moveShared(i, 1)} aria-label="Общее правило ниже">↓</button>
                                        <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={() => edit(rule, true)} aria-label="Изменить общее правило">✎</button>
                                    </>
                                )}
                                {canShare && (
                                    <button type="button" className="btn btn-ghost btn-sm" disabled={busy} aria-label="Удалить общее правило"
                                        onClick={() => saveShared(shared.filter(r => r.id !== rule.id))}>✕</button>
                                )}
                            </li>
                        ))}
                    </ul>
                </div>
            )}

            <form onSubmit={add} className="tbl-rule-form">
                {error && <div className="alert" role="alert">{error}</div>}
                <div className="tbl-rule-row">
                    <select className="form-input" aria-label="Колонка" value={form.column} onChange={e => chooseColumn(e.target.value)}>
                        {columns.map(c => <option key={c.key} value={c.key}>{c.label}</option>)}
                    </select>
                    <select className="form-input" aria-label="Условие" value={form.op} onChange={e => set({ op: e.target.value, value: "", value2: "" })}>
                        {column && opsFor(column.type).map(o => <option key={o.key} value={o.key}>{o.label}</option>)}
                    </select>
                    {op?.input === "option" && column?.options?.length ? (
                        <select className="form-input" aria-label="Значение" value={form.value} onChange={e => set({ value: e.target.value })}>
                            <option value="">— выберите —</option>
                            {column.options.map(o => <option key={o} value={o}>{o}</option>)}
                        </select>
                    ) : op?.input ? (
                        <input
                            className="form-input" aria-label="Значение" placeholder="значение" value={form.value}
                            type={op.input === "number" ? "number" : op.input === "date" ? "date" : "text"} step="any" maxLength={100}
                            onChange={e => set({ value: e.target.value })}
                        />
                    ) : null}
                    {op?.second && (
                        <input className="form-input" aria-label="Второе значение" placeholder="и" type="number" step="any" value={form.value2} onChange={e => set({ value2: e.target.value })} />
                    )}
                </div>
                <div className="tbl-rule-row">
                    <select className="form-input tbl-group-op" aria-label="Что оформлять" value={form.target} onChange={e => set({ target: e.target.value })}>
                        <option value="cell">ячейку</option>
                        <option value="row">всю строку</option>
                    </select>
                    <select className="form-input tbl-group-op" aria-label="Цвет текста" value={form.textColor} onChange={e => set({ textColor: e.target.value })}>
                        <option value="">цвет текста: обычный</option>
                        {FILL_PALETTE.map(p => <option key={p.key} value={p.key}>текст: {p.label.toLowerCase()}</option>)}
                    </select>
                    <label className="tbl-hint">
                        <input type="checkbox" checked={form.bold} onChange={e => set({ bold: e.target.checked })} /> Жирный
                    </label>
                </div>
                <div className="tbl-rule-row">
                    <span className="tbl-fillbar-label">Фон:</span>
                    <button type="button" className={`btn btn-ghost btn-sm${form.color ? "" : " is-picked"}`} aria-pressed={!form.color} onClick={() => set({ color: "" })}>без фона</button>
                    {FILL_PALETTE.map(p => (
                        <button
                            key={p.key} type="button" className={`tbl-swatch ${fillClass(p.key)}${form.color === p.key ? " is-picked" : ""}`}
                            title={p.label} aria-label={p.label} aria-pressed={form.color === p.key} onClick={() => set({ color: p.key })}
                        />
                    ))}
                    {editing && <button type="button" className="btn btn-ghost btn-sm" style={{ marginLeft: "auto" }} onClick={() => setEditing(null)}>Отмена</button>}
                    <button type="submit" className="btn btn-primary btn-sm" disabled={busy} style={editing ? undefined : { marginLeft: "auto" }}>{editing ? "Сохранить правило" : "Добавить правило"}</button>
                </div>
            </form>
        </Modal>
    );
}
