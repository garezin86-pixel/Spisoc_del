import { useState } from "react";
import { Modal } from "../../components/Modal";
import { createUserTable } from "./tablesApi";
import { ColumnsEditor, VisibilitySelect, useRun } from "./modalKit";
import { columnsPayload, newColumnDraft, validateColumns, validateTableName } from "./userTables";

// Новая таблица: название, доступ и колонки (колонки можно добавить и позже в настройках).
export function CreateTableModal({ token, onClose, onCreated }) {
    const [name, setName] = useState("");
    const [visibility, setVisibility] = useState("shared");
    const [drafts, setDrafts] = useState([newColumnDraft()]);
    const { busy, error, setError, run } = useRun();

    const submit = async e => {
        e.preventDefault();
        const problem = validateTableName(name) ?? validateColumns(drafts.filter(d => d.name.trim() || d.data_type !== "text"));
        if (problem) { setError(problem); return; }
        const filled = drafts.filter(d => d.name.trim());
        const table = await run(() => createUserTable(token, { name: name.trim(), visibility, columns: columnsPayload(filled) }));
        if (table) { onCreated?.(table); onClose(); }
    };

    return (
        <Modal title="Новая таблица" onClose={onClose} width={640}>
            <form onSubmit={submit} noValidate>
                {error && <div className="alert" role="alert" style={{ marginBottom: 10 }}>{error}</div>}
                <div className="form-group">
                    <label className="form-label" htmlFor="tbl-new-name">Название</label>
                    <input id="tbl-new-name" className="form-input" value={name} maxLength={100} autoFocus onChange={e => setName(e.target.value)} />
                </div>
                <div className="form-group">
                    <label className="form-label" htmlFor="tbl-new-visibility">Кто видит</label>
                    <VisibilitySelect id="tbl-new-visibility" value={visibility} onChange={setVisibility} />
                    {visibility === "restricted" && <div className="tbl-hint">Участников можно добавить в настройках таблицы после создания.</div>}
                </div>
                <div className="form-group">
                    <div className="form-label">Колонки</div>
                    <ColumnsEditor drafts={drafts} onChange={setDrafts} disabled={busy} />
                </div>
                <div className="tbl-modal-actions">
                    <button type="button" className="btn btn-ghost" onClick={onClose}>Отмена</button>
                    <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? "Создаю…" : "Создать"}</button>
                </div>
            </form>
        </Modal>
    );
}
