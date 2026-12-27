import { useEffect, useState } from "react";
import { Modal } from "../../components/Modal";
import { useRun } from "./modalKit";
import { copyUserTable, getTableJournal, setTableArchived, updateUserTable } from "./tablesApi";

// Управление своей таблицей: копия — для всех, кто её видит; папка, шаблон, архив и журнал — для управляющих.
export function ManageTableModal({ token, table, onClose, onChanged, onCopied }) {
    const [copyName, setCopyName] = useState(`${table.name} (копия)`.slice(0, 100));
    const [withData, setWithData] = useState(false);
    const [folder, setFolder] = useState(table.folder ?? "");
    const [isTemplate, setTemplate] = useState(Boolean(table.is_template));
    const [journal, setJournal] = useState(null);
    const { busy, error, setError, run } = useRun();

    useEffect(() => {
        if (!table.can_manage) return undefined;
        let cancelled = false;
        getTableJournal(token, table.id).then(list => { if (!cancelled) setJournal(list); }).catch(e => { if (!cancelled) setError(e.message); });
        return () => { cancelled = true; };
    }, [token, table.id, table.can_manage, setError]);

    const copy = () => run(async () => {
        const created = await copyUserTable(token, table.id, { name: copyName, with_data: withData });
        onClose();
        await onCopied(created);
    });
    const save = () => run(async () => {
        await updateUserTable(token, table.id, { folder: folder.trim() || null, is_template: isTemplate });
        onClose();
        await onChanged();
    });
    const archive = () => run(async () => {
        await setTableArchived(token, table.id, true);
        onClose();
        await onChanged();
    });

    return (
        <Modal title={`Управление: ${table.name}`} onClose={onClose} width={560}>
            {error && <div className="alert" role="alert">{error}</div>}
            <div className="form-label">Копия</div>
            <div className="tbl-rule-row">
                <input className="form-input" value={copyName} maxLength={100} aria-label="Название копии" onChange={e => setCopyName(e.target.value)} />
                <label className="tbl-hint"><input type="checkbox" checked={withData} onChange={e => setWithData(e.target.checked)} /> со строками</label>
                <button type="button" className="btn btn-ghost btn-sm" disabled={busy || !copyName.trim()} onClick={copy}>Копировать</button>
            </div>
            {table.can_manage && (
                <>
                    <div className="form-label">Папка и шаблон</div>
                    <div className="tbl-rule-row">
                        <input className="form-input" value={folder} maxLength={80} placeholder="без папки" aria-label="Папка" onChange={e => setFolder(e.target.value)} />
                        <label className="tbl-hint"><input type="checkbox" checked={isTemplate} onChange={e => setTemplate(e.target.checked)} /> это шаблон</label>
                        <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={save}>Сохранить</button>
                    </div>
                    <div className="tbl-rule-row">
                        <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={archive}>В архив</button>
                        <span className="tbl-hint">Таблица исчезнет из списка и станет только для чтения. Вернуть можно из «Архива».</span>
                    </div>
                    <div className="form-label">Журнал операций</div>
                    {!journal && <div className="tbl-hint">Загрузка…</div>}
                    {journal && journal.length === 0 && <div className="tbl-hint">Записей пока нет.</div>}
                    <ul className="tbl-journal">
                        {(journal ?? []).map(e => (
                            <li key={e.id}>
                                <span className="tbl-hint">{new Date(/(Z|[+-]\d\d:?\d\d)$/.test(e.created_at) ? e.created_at : `${e.created_at}Z`).toLocaleString("ru-RU")} · {e.username ?? "—"}</span>
                                <div>{e.summary}</div>
                            </li>
                        ))}
                    </ul>
                </>
            )}
        </Modal>
    );
}
