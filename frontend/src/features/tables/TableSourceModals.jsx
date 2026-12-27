import { useEffect, useState } from "react";
import { Modal } from "../../components/Modal";
import { compactFilters } from "./filterTree";
import { useRun } from "./modalKit";
import { createFromSelection, createFromTemplate, listAllUserTables, listTemplates, setTableArchived } from "./tablesApi";

/** Новая таблица из встроенного или своего шаблона. */
export function TemplateModal({ token, onClose, onCreated }) {
    const [items, setItems] = useState(null);
    const [picked, setPicked] = useState("");
    const [name, setName] = useState("");
    const { busy, error, setError, run } = useRun();
    useEffect(() => {
        let cancelled = false;
        listTemplates(token).then(list => { if (!cancelled) setItems(list); }).catch(e => { if (!cancelled) setError(e.message); });
        return () => { cancelled = true; };
    }, [token, setError]);
    const current = items?.find(t => t.key === picked);
    const submit = e => {
        e.preventDefault();
        run(async () => {
            const created = await createFromTemplate(token, { template: picked, name });
            onClose();
            await onCreated(created);
        });
    };
    return (
        <Modal title="Таблица из шаблона" onClose={onClose} width={520}>
            <form onSubmit={submit} className="tbl-rule-form">
                {error && <div className="alert" role="alert">{error}</div>}
                {!items && <div className="tbl-hint">Загрузка…</div>}
                <select className="form-input" aria-label="Шаблон" value={picked} onChange={e => { setPicked(e.target.value); setName(items.find(t => t.key === e.target.value)?.name ?? ""); }}>
                    <option value="">выберите шаблон…</option>
                    {(items ?? []).map(t => <option key={t.key} value={t.key}>{t.name}</option>)}
                </select>
                {current && <div className="tbl-hint">{current.description} Колонки: {current.columns.join(", ")}.</div>}
                <input className="form-input" value={name} maxLength={100} placeholder="Название таблицы" aria-label="Название таблицы" onChange={e => setName(e.target.value)} />
                <div className="tbl-modal-actions">
                    <button type="submit" className="btn btn-primary btn-sm" disabled={busy || !picked || !name.trim()}>Создать</button>
                </div>
            </form>
        </Modal>
    );
}

/** Таблица со ссылками на записи текущей выборки CRM. */
export function SelectionModal({ token, source, total, filters, search, columns, onClose, onCreated }) {
    const [name, setName] = useState("");
    const { busy, error, run } = useRun();
    const submit = e => {
        e.preventDefault();
        run(async () => {
            const created = await createFromSelection(token, { name, source, filters: compactFilters(filters), search: search || null, columns });
            onClose();
            await onCreated(created);
        });
    };
    return (
        <Modal title="Таблица из выборки" onClose={onClose} width={480}>
            <form onSubmit={submit} className="tbl-rule-form">
                {error && <div className="alert" role="alert">{error}</div>}
                <p className="tbl-modal-text">
                    Записей в выборке: {total}. В новой таблице будут ссылки на них (не копии полей), свои колонки добавите потом.
                </p>
                <input className="form-input" value={name} maxLength={100} placeholder="Название таблицы" aria-label="Название таблицы" onChange={e => setName(e.target.value)} />
                <div className="tbl-modal-actions">
                    <button type="submit" className="btn btn-primary btn-sm" disabled={busy || !name.trim()}>Создать</button>
                </div>
            </form>
        </Modal>
    );
}

/** Архив: вернуть таблицу может тот, кто ей управляет. */
export function ArchiveModal({ token, onClose, onRestored }) {
    const [items, setItems] = useState(null);
    const { busy, error, setError, run } = useRun();
    useEffect(() => {
        let cancelled = false;
        listAllUserTables(token)
            .then(list => { if (!cancelled) setItems(list.filter(t => t.archived)); })
            .catch(e => { if (!cancelled) setError(e.message); });
        return () => { cancelled = true; };
    }, [token, setError]);
    const restore = table => run(async () => {
        await setTableArchived(token, table.id, false);
        setItems(list => list.filter(t => t.id !== table.id));
        await onRestored();
    });
    return (
        <Modal title="Архив таблиц" onClose={onClose} width={480}>
            {error && <div className="alert" role="alert">{error}</div>}
            {!items && <div className="tbl-hint">Загрузка…</div>}
            {items && items.length === 0 && <div className="tbl-hint">Архив пуст.</div>}
            <ul className="tbl-rules">
                {(items ?? []).map(t => (
                    <li key={t.id} className="tbl-rule">
                        <span className="tbl-rule-text">{t.name}</span>
                        {t.can_manage && <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={() => restore(t)}>Вернуть</button>}
                    </li>
                ))}
            </ul>
        </Modal>
    );
}
