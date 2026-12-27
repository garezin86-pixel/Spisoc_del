import { useState } from "react";
import { Modal } from "../../components/Modal";
import { useRun } from "./modalKit";
import { findDuplicates } from "./tablesApi";

const MAX_SHOWN_ROWS = 100; // столько значений принимает фильтр «in»

// Поиск дубликатов своей таблицы: отметить колонки, получить группы строк с одинаковыми значениями.
export function DuplicatesModal({ token, tableId, columns, onClose, onShow }) {
    // колонки берутся из /meta: у связей ищем по id, формулы и служебные колонки не участвуют
    const own = columns.filter(c => /^c\d+$/.test(c.key) && c.formula == null);
    const [picked, setPicked] = useState([]);
    const [report, setReport] = useState(null);
    const { busy, error, run } = useRun();
    const toggle = key => { setReport(null); setPicked(p => (p.includes(key) ? p.filter(k => k !== key) : [...p, key])); };
    const search = async () => {
        const result = await run(() => findDuplicates(token, tableId, picked));
        if (result) setReport(result);
    };
    const label = key => own.find(c => c.key === key)?.label ?? key;

    return (
        <Modal title="Поиск дубликатов" onClose={onClose} width={620}>
            <p className="tbl-modal-text">Дубликаты — строки, где совпадают все отмеченные колонки. Регистр не важен.</p>
            {error && <div className="alert" role="alert">{error}</div>}
            <div className="tbl-rule-row">
                {own.map(c => (
                    <label key={c.key} className="tbl-hint">
                        <input type="checkbox" checked={picked.includes(c.key)} onChange={() => toggle(c.key)} /> {c.label}
                    </label>
                ))}
            </div>
            <div className="tbl-modal-actions">
                <button type="button" className="btn btn-primary btn-sm" disabled={busy || !picked.length} onClick={search}>
                    {busy ? "Ищу…" : "Найти"}
                </button>
            </div>
            {report && report.total_groups === 0 && <div className="tbl-hint">Дубликатов нет.</div>}
            {report && report.total_groups > 0 && (
                <div>
                    <div className="tbl-hint">
                        Групп: {report.total_groups}, строк в них: {report.total_rows}{report.truncated ? " (показаны первые 200 групп)" : ""}
                    </div>
                    <ul className="tbl-rules">
                        {report.groups.map(g => (
                            <li key={g.row_ids[0]} className="tbl-rule">
                                <span className="tbl-rule-text">
                                    {report.columns.map(k => `${label(k)}: ${g.labels?.[k] ?? g.values[k] ?? "пусто"}`).join(" · ")} — строки № {g.row_ids.join(", ")}
                                </span>
                                <button type="button" className="btn btn-ghost btn-sm" onClick={() => { onShow(g.row_ids.slice(0, MAX_SHOWN_ROWS)); onClose(); }}>
                                    Показать
                                </button>
                            </li>
                        ))}
                    </ul>
                </div>
            )}
        </Modal>
    );
}
