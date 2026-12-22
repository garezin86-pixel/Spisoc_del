import { useEffect, useState } from "react";
import { Modal } from "../../components/Modal";
import { actorName, describeChange, formatWhen } from "./cellHistory";
import { getCellHistory } from "./tablesApi";

const FIRST_PAGE = 50;
const ALL = 200; // больше сервер не отдаёт

// Окно «История изменений ячейки»: кто, когда и что поменял, от новых изменений к старым.
export function CellHistoryModal({ token, source, rowId, column, onClose }) {
    const [limit, setLimit] = useState(FIRST_PAGE);
    const [state, setState] = useState({ loading: true, error: null, data: null });

    useEffect(() => {
        let cancelled = false;
        setState(s => ({ ...s, loading: true, error: null }));
        getCellHistory(token, source, rowId, column.key, limit)
            .then(data => { if (!cancelled) setState({ loading: false, error: null, data }); })
            .catch(e => { if (!cancelled) setState({ loading: false, error: e.message || "Не удалось загрузить историю", data: null }); });
        return () => { cancelled = true; };
    }, [token, source, rowId, column.key, limit]);

    const { loading, error, data } = state;
    return (
        <Modal title={`История: ${column.label}`} onClose={onClose} width={620}>
            {loading && !data && <div className="tbl-hint">Загружаю…</div>}
            {error && <div className="alert" role="alert">{error}</div>}
            {data && !data.supported && <div className="tbl-hint">{data.reason ?? "У этой колонки истории изменений нет."}</div>}
            {data?.supported && data.items.length === 0 && <div className="tbl-hint">Изменений пока нет: ячейку ни разу не заполняли.</div>}
            {data?.supported && data.items.length > 0 && (
                <ol className="tbl-history" aria-label="Изменения ячейки">
                    {data.items.map(item => {
                        const change = describeChange(item, column);
                        return (
                            <li key={item.id} className="tbl-history-item">
                                <div className="tbl-history-meta">
                                    <time dateTime={item.at ?? undefined}>{formatWhen(item.at)}</time>
                                    <span>{actorName(item)}</span>
                                    <span className="tbl-history-verb">{change.verb}</span>
                                </div>
                                <div className="tbl-history-change">
                                    {change.verb === "Задано" ? <b>{change.to}</b> : (
                                        <>
                                            <span className="tbl-history-old">{change.from}</span>
                                            <span aria-hidden="true"> → </span>
                                            <span className="sr-only">на</span>
                                            <b>{change.to}</b>
                                        </>
                                    )}
                                </div>
                            </li>
                        );
                    })}
                </ol>
            )}
            {data?.truncated && (
                <div className="tbl-history-more">
                    Показаны последние {data.items.length} изменений.
                    {limit < ALL && (
                        <button type="button" className="btn btn-ghost btn-sm" disabled={loading} onClick={() => setLimit(ALL)}>
                            Показать до {ALL}
                        </button>
                    )}
                </div>
            )}
        </Modal>
    );
}
