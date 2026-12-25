import { useState } from "react";
import { Modal } from "../../components/Modal";
import { useRun } from "./modalKit";
import { createView, updateView } from "./tablesApi";
import { definitionSummary, parseViewName } from "./views";

// Сохранение вида (mode="create": новый вид с текущими колонками, фильтрами и сортировкой) и переименование
// (mode="rename": название и, для admin и manager, видимость). Общие виды создают и делают общими admin и manager.
export function SaveViewModal({ token, mode = "create", source, definition, view = null, initialName = "", canShare = false, onClose, onSaved }) {
    const [name, setName] = useState(view?.name ?? initialName);
    const [visibility, setVisibility] = useState(view?.visibility ?? "private");
    const { busy, error, setError, run } = useRun();
    const rename = mode === "rename";

    const submit = async e => {
        e.preventDefault();
        const parsed = parseViewName(name);
        if (!parsed.ok) { setError(parsed.error); return; }
        const saved = await run(() => (rename
            ? updateView(token, view.id, { name: parsed.value, ...(canShare && visibility !== view.visibility ? { visibility } : {}) })
            : createView(token, { name: parsed.value, source, visibility, ...definition })));
        if (saved) { onSaved?.(saved); onClose(); }
    };

    return (
        <Modal title={rename ? "Переименовать вид" : "Сохранить вид"} onClose={onClose} width={480}>
            <form onSubmit={submit} noValidate>
                {error && <div className="alert" role="alert" style={{ marginBottom: 10 }}>{error}</div>}
                <div className="form-group">
                    <label className="form-label" htmlFor="tbl-view-name">Название</label>
                    <input id="tbl-view-name" className="form-input" value={name} maxLength={100} autoFocus onChange={e => setName(e.target.value)} />
                </div>
                {(canShare || !rename) && (
                    <div className="form-group">
                        <label className="form-label" htmlFor="tbl-view-vis">Кто видит</label>
                        <select id="tbl-view-vis" className="form-input" value={visibility} disabled={!canShare} onChange={e => setVisibility(e.target.value)}>
                            <option value="private">Только я</option>
                            <option value="shared">Вся компания</option>
                        </select>
                        {!canShare && <div className="tbl-hint">Общие виды создают admin и manager.</div>}
                    </div>
                )}
                {!rename && <div className="tbl-hint">{definitionSummary(definition)}.</div>}
                <div className="tbl-modal-actions">
                    <button type="button" className="btn btn-ghost" onClick={onClose}>Отмена</button>
                    <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? "Сохраняю…" : "Сохранить"}</button>
                </div>
            </form>
        </Modal>
    );
}
