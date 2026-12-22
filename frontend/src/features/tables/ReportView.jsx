import { useEffect, useRef, useState } from "react";
import { downloadFile } from "../../api";
import { formatMoney, plural } from "../../constants/crm";
import { getReport } from "./tablesApi";
import {
    canExport, currencyColumns, exportFallbackName, groupTitle, groupableColumns, reportExportPath, totalIn, validGroupBy,
} from "./reports";

// Сводка таблицы: строки по тем же условиям, что и в таблице, сгруппированные по колонке — количество и суммы
// отдельно по каждой валюте (в разных валютах суммы не складываются). Обновляется вместе с таблицей (refreshKey).
export function ReportView({ token, source, meta, filters, canManage, refreshKey = 0 }) {
    const [groupBy, setGroupBy] = useState(() => validGroupBy(meta, null));
    const [report, setReport] = useState(null);
    const [error, setError] = useState(null);
    const [loading, setLoading] = useState(false);
    const [exporting, setExporting] = useState(false);
    const seqRef = useRef(0);

    const columns = groupableColumns(meta);
    const activeGroupBy = validGroupBy(meta, groupBy); // колонку могли убрать (удалили поле) — берём подходящую
    const filtersId = JSON.stringify(filters);

    useEffect(() => {
        if (!activeGroupBy) return undefined;
        const id = ++seqRef.current;
        setLoading(true);
        getReport(token, source, { groupBy: activeGroupBy, filters })
            .then(result => { if (seqRef.current === id) { setReport(result); setError(null); } })
            .catch(e => { if (seqRef.current === id) setError(e.message); })
            .finally(() => { if (seqRef.current === id) setLoading(false); });
        return () => { seqRef.current += 1; };
        // filtersId заменяет сам массив: иначе запрос уходил бы при каждой перерисовке
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [token, source, meta, activeGroupBy, filtersId, refreshKey]);

    const download = async (format = "csv") => {
        setExporting(true);
        setError(null);
        try {
            await downloadFile({ path: reportExportPath(source, { groupBy: activeGroupBy, filters, format }), token, fallbackName: exportFallbackName(source, true, format) });
        } catch (e) {
            setError(e.message);
        } finally {
            setExporting(false);
        }
    };

    if (!activeGroupBy) return <div className="tbl-hint">В этой таблице нет колонок, по которым можно строить сводку.</div>;

    const currencies = report ? currencyColumns(report) : [];
    const measure = report?.measure;
    const cell = (group, currency) => {
        const total = totalIn(group, currency);
        return total ? formatMoney(total.sum, currency) : <span className="tbl-empty">—</span>;
    };

    return (
        <div className="tbl-report-view">
            <div className="tbl-report-bar">
                <label className="tbl-views-label" htmlFor="tbl-group-by">Группировать по</label>
                <select id="tbl-group-by" className="form-input" value={activeGroupBy} onChange={e => setGroupBy(e.target.value)}>
                    {columns.map(c => <option key={c.key} value={c.key}>{c.label}</option>)}
                </select>
                {canExport({ source, canManage }) && report && (
                    <>
                        <button type="button" className="btn btn-ghost btn-sm" disabled={exporting} onClick={() => download("csv")}>
                            {exporting ? "Готовлю…" : "Выгрузить сводку (CSV)"}
                        </button>
                        <button type="button" className="btn btn-ghost btn-sm" disabled={exporting} onClick={() => download("xlsx")}>
                            Выгрузить сводку (XLSX)
                        </button>
                    </>
                )}
            </div>
            {error && <div className="alert" role="alert">{error}</div>}
            {!report && !error && <div className="tbl-status">Загрузка…</div>}
            {report && report.total.count === 0 && <div className="empty-state"><p>По этим условиям данных нет.</p></div>}
            {report && report.total.count > 0 && (
                <div className={`tbl-report-wrap${loading ? " is-loading" : ""}`}>
                    <table className="tbl-report-table">
                        <thead>
                            <tr>
                                <th scope="col">{report.group_label}</th>
                                <th scope="col" className="tbl-num">Количество</th>
                                {currencies.map(c => <th key={c} scope="col" className="tbl-num">{measure?.label ?? "Сумма"}, {c}</th>)}
                            </tr>
                        </thead>
                        <tbody>
                            {report.groups.map(g => (
                                <tr key={String(g.key ?? "none")}>
                                    <th scope="row">{groupTitle(g, report.group_by)}</th>
                                    <td className="tbl-num">{g.count}</td>
                                    {currencies.map(c => <td key={c} className="tbl-num">{cell(g, c)}</td>)}
                                </tr>
                            ))}
                        </tbody>
                        <tfoot>
                            <tr>
                                <th scope="row">Итого</th>
                                <td className="tbl-num">{report.total.count}</td>
                                {currencies.map(c => <td key={c} className="tbl-num">{cell(report.total, c)}</td>)}
                            </tr>
                        </tfoot>
                    </table>
                </div>
            )}
            {report?.truncated && (
                <div className="tbl-hint">
                    Показаны первые {report.groups.length} из {report.total_groups} {plural(report.total_groups, "группы", "групп", "групп")}; итог считается по всем.
                    Добавьте условия фильтра, чтобы сузить сводку.
                </div>
            )}
            {measure && currencies.length > 1 && <div className="tbl-hint">Суммы в разных валютах не складываются: у каждой валюты своя колонка.</div>}
        </div>
    );
}
