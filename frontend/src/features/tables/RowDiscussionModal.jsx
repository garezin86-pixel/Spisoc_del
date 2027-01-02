import { useCallback, useEffect, useState } from "react";
import { Modal } from "../../components/Modal";
import { useRun } from "./modalKit";
import { addRowComment, deleteRowItem, downloadRowFile, getDiscussion, uploadRowFile } from "./tablesApi";

const toDate = value => new Date(/(Z|[+-]\d\d:?\d\d)$/.test(value) ? value : `${value}Z`).toLocaleString("ru-RU");
export const fileSize = bytes => (bytes < 1024 ? `${bytes} Б` : bytes < 1048576 ? `${Math.round(bytes / 1024)} КБ` : `${(bytes / 1048576).toFixed(1)} МБ`);

/** Список комментариев и файлов строки. Писать могут те, кто вправе менять строки. */
export function DiscussionBody({ data, busy, onDeleteComment, onDeleteFile, onDownload }) {
    return (
        <>
            <div className="form-label">Комментарии</div>
            {data.comments.length === 0 && <div className="tbl-hint">Пока нет.</div>}
            <ul className="tbl-journal">
                {data.comments.map(c => (
                    <li key={c.id}>
                        <span className="tbl-hint">{c.author ?? "—"} · {toDate(c.created_at)}</span>
                        <div className="tbl-comment">{c.text}</div>
                        {c.can_delete && <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={() => onDeleteComment(c.id)}>Удалить</button>}
                    </li>
                ))}
            </ul>
            <div className="form-label">Файлы</div>
            {data.files.length === 0 && <div className="tbl-hint">Пока нет.</div>}
            <ul className="tbl-rules">
                {data.files.map(f => (
                    <li key={f.id} className="tbl-rule">
                        <span className="tbl-rule-text">{f.filename} <span className="tbl-hint">{fileSize(f.file_size)} · {f.uploader ?? "—"}</span></span>
                        <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={() => onDownload(f)}>Скачать</button>
                        {f.can_delete && <button type="button" className="btn btn-ghost btn-sm" aria-label={`Удалить файл ${f.filename}`} disabled={busy} onClick={() => onDeleteFile(f.id)}>✕</button>}
                    </li>
                ))}
            </ul>
        </>
    );
}

export function RowDiscussionModal({ token, tableId, rowId, onClose }) {
    const [data, setData] = useState(null);
    const [text, setText] = useState("");
    const { busy, error, setError, run } = useRun();
    const load = useCallback(
        () => getDiscussion(token, tableId, rowId).then(setData).catch(e => setError(e.message)),
        [token, tableId, rowId, setError],
    );
    useEffect(() => { load(); }, [load]);

    const act = action => run(async () => { await action(); await load(); return true; });
    const send = async e => {
        e.preventDefault();
        if (await act(() => addRowComment(token, tableId, rowId, text))) setText("");
    };
    const upload = e => {
        const file = e.target.files?.[0];
        e.target.value = "";
        if (file) act(() => uploadRowFile(token, tableId, rowId, file));
    };

    return (
        <Modal title={`Строка № ${rowId}: обсуждение и файлы`} onClose={onClose} width={560}>
            {error && <div className="alert" role="alert">{error}</div>}
            {!data && !error && <div className="tbl-hint">Загрузка…</div>}
            {data && (
                <>
                    <DiscussionBody
                        data={data} busy={busy}
                        onDeleteComment={id => act(() => deleteRowItem(token, tableId, rowId, "comments", id))}
                        onDeleteFile={id => act(() => deleteRowItem(token, tableId, rowId, "files", id))}
                        onDownload={f => run(() => downloadRowFile(token, tableId, rowId, f))}
                    />
                    {data.can_write && (
                        <form onSubmit={send} className="tbl-rule-form">
                            <textarea className="form-input" rows={3} maxLength={2000} placeholder="Комментарий" aria-label="Комментарий" value={text} onChange={e => setText(e.target.value)} />
                            <div className="tbl-rule-row">
                                <label className="tbl-hint">Прикрепить файл (до 20 МБ) <input type="file" disabled={busy} onChange={upload} /></label>
                                <button type="submit" className="btn btn-primary btn-sm" style={{ marginLeft: "auto" }} disabled={busy || !text.trim()}>Отправить</button>
                            </div>
                        </form>
                    )}
                </>
            )}
        </Modal>
    );
}
