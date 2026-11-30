import { useCallback, useEffect, useState } from "react";
import { Modal } from "../../components/Modal";
import { ColumnsEditor, useRun } from "./modalKit";
import { ColumnRow } from "./TableSettingsModal";
import { createCustomField, deleteCustomField, listCustomFields, updateCustomField } from "./tablesApi";
import { ENTITIES, MAX_FIELDS, fieldAsColumn, fieldPayload, fieldsLeft, validateNewFields } from "./customFields";
import { FILE_COLUMN_TYPES, moveColumnRequests, newColumnDraft } from "./userTables";

// Свои поля клиентов и сделок (для admin и manager): список, переименование, значения списка, порядок, удаление,
// добавление. Значения полей правятся в самих таблицах; колонки `cf_<id>` появляются там сразу. Тип не меняется.
export function CustomFieldsModal({ token, initialEntity = "client", onClose, onChanged }) {
    const [entity, setEntity] = useState(initialEntity);
    const [fields, setFields] = useState(null);
    const [loadError, setLoadError] = useState(null);
    const [drafts, setDrafts] = useState([newColumnDraft()]);
    const { busy, error, setError, run } = useRun();

    const reload = useCallback(async () => {
        const list = await listCustomFields(token, entity);
        setFields(list);
        return list;
    }, [token, entity]);

    useEffect(() => {
        let cancelled = false;
        setFields(null);
        setLoadError(null);
        listCustomFields(token, entity)
            .then(list => { if (!cancelled) setFields(list); })
            .catch(e => { if (!cancelled) setLoadError(e.message); });
        return () => { cancelled = true; };
    }, [token, entity]);

    const changed = async () => { await reload(); onChanged?.(); };
    const sorted = fields ? [...fields].sort((a, b) => a.position - b.position || a.id - b.id) : [];

    const save = async (column, patch) => {
        const done = await run(async () => { await updateCustomField(token, column.id, patch); return true; });
        if (done) await changed();
    };
    const move = async (column, delta) => {
        const requests = moveColumnRequests(fields.map(fieldAsColumn), column.id, delta);
        if (!requests) return;
        const done = await run(async () => {
            for (const r of requests) await updateCustomField(token, r.id, { position: r.position });
            return true;
        });
        if (done) await changed();
    };
    const remove = async column => {
        if (!window.confirm(`Удалить поле «${column.name}»? Колонка исчезнет из таблиц, значения останутся в базе.`)) return;
        const done = await run(async () => { await deleteCustomField(token, column.id); return true; });
        if (done) await changed();
    };
    const add = async () => {
        const problem = validateNewFields(fields, drafts);
        if (problem) { setError(problem); return; }
        const done = await run(async () => {
            for (const draft of drafts.filter(d => d.name.trim())) await createCustomField(token, fieldPayload(entity, draft));
            return true;
        });
        if (done) { setDrafts([newColumnDraft()]); await changed(); }
    };

    return (
        <Modal title="Свои поля" onClose={onClose} width={680}>
            <div className="tbl-tabs" role="tablist">
                {ENTITIES.map(e => (
                    <button
                        key={e.value} type="button" role="tab" aria-selected={entity === e.value} disabled={busy}
                        className={`btn btn-sm ${entity === e.value ? "btn-primary" : "btn-ghost"}`}
                        onClick={() => { setEntity(e.value); setError(null); setDrafts([newColumnDraft()]); }}
                    >
                        {e.label}
                    </button>
                ))}
            </div>
            <div className="tbl-hint" style={{ marginTop: 8 }}>
                Поля клиентов видны в таблицах «Клиенты», «Сделки» и «Оборудование» (в двух последних — только чтение), поля сделок — в «Сделки» и «Оборудование».
            </div>
            {error && <div className="alert" role="alert" style={{ margin: "10px 0" }}>{error}</div>}
            {loadError && <div className="alert" role="alert" style={{ margin: "10px 0" }}>{loadError}</div>}
            {!fields && !loadError && <div className="tbl-status">Загрузка…</div>}
            {fields && (
                <div>
                    {sorted.length === 0 && <div className="tbl-hint" style={{ marginTop: 8 }}>Своих полей пока нет.</div>}
                    {sorted.map((f, i) => (
                        <ColumnRow
                            key={f.id} column={fieldAsColumn(f)} first={i === 0} last={i === sorted.length - 1} busy={busy}
                            saveLabel="Сохранить поле" onSave={save} onMove={move} onDelete={remove}
                        />
                    ))}
                    <div className="form-label" style={{ marginTop: 14 }}>Добавить поля ({sorted.length} из {MAX_FIELDS})</div>
                    <ColumnsEditor drafts={drafts} onChange={setDrafts} types={FILE_COLUMN_TYPES} disabled={busy} max={fieldsLeft(fields)} />
                    <div className="tbl-modal-actions">
                        <button type="button" className="btn btn-ghost" onClick={onClose}>Закрыть</button>
                        <button type="button" className="btn btn-primary" disabled={busy || fieldsLeft(fields) === 0} onClick={add}>Добавить</button>
                    </div>
                </div>
            )}
        </Modal>
    );
}
