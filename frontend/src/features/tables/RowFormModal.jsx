import { useState } from "react";
import { Modal } from "../../components/Modal";
import { useRun } from "./modalKit";
import { rowValues } from "./userTables";

const LINK_TYPES = ["client", "deal", "user"];

// Обязательные значения перед добавлением или копированием строки: без них сервер строку не примет.
export function RowFormModal({ title, fields, onSubmit, onClose }) {
    const [draft, setDraft] = useState({});
    const { busy, error, setError, run } = useRun();
    const submit = async e => {
        e.preventDefault();
        const result = rowValues(fields, draft);
        if (result.error) { setError(result.error); return; }
        const done = await run(async () => { await onSubmit(result.values); return true; });
        if (done) onClose();
    };
    return (
        <Modal title={title} onClose={onClose} width={460}>
            <form onSubmit={submit} className="tbl-rule-form">
                {error && <div className="alert" role="alert">{error}</div>}
                {fields.map(c => {
                    const set = value => setDraft(d => ({ ...d, [c.key]: value }));
                    return (
                        <label key={c.key} className="form-label">
                            {c.name}{LINK_TYPES.includes(c.data_type) ? " (номер записи)" : ""}
                            {c.data_type === "select" ? (
                                <select className="form-input" value={draft[c.key] ?? ""} onChange={e => set(e.target.value)}>
                                    <option value="">выберите…</option>
                                    {(c.options ?? []).map(o => <option key={o} value={o}>{o}</option>)}
                                </select>
                            ) : c.data_type === "multiselect" ? (
                                <select multiple className="form-input" value={draft[c.key] ?? []} onChange={e => set([...e.target.selectedOptions].map(o => o.value))}>
                                    {(c.options ?? []).map(o => <option key={o} value={o}>{o}</option>)}
                                </select>
                            ) : c.data_type === "long_text" ? (
                                <textarea className="form-input" rows={4} value={draft[c.key] ?? ""} onChange={e => set(e.target.value)} />
                            ) : (
                                <input
                                    className="form-input" type={c.data_type === "date" ? "date" : c.data_type === "datetime" ? "datetime-local" : "text"} value={draft[c.key] ?? ""}
                                    inputMode={c.data_type === "number" || LINK_TYPES.includes(c.data_type) ? "decimal" : undefined}
                                    onChange={e => set(e.target.value)}
                                />
                            )}
                        </label>
                    );
                })}
                <div className="tbl-modal-actions">
                    <button type="submit" className="btn btn-primary btn-sm" disabled={busy}>{busy ? "Сохраняю…" : "Добавить строку"}</button>
                </div>
            </form>
        </Modal>
    );
}
