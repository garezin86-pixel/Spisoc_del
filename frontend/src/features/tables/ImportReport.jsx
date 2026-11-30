import { plural } from "../../constants/crm";
import { reportCount } from "./userTables";

const issues = (list, title, color) => list.length > 0 && (
    <details className="tbl-issues">
        <summary style={{ color }}>{title}: {list.length}</summary>
        <ul>{list.map((i, n) => <li key={n}>строка {i.row}: {i.message}</li>)}</ul>
    </details>
);

// Отчёт импорта (предпросмотр и результат): сколько строк, ошибки, предупреждения, первые строки.
export function ImportReport({ report }) {
    const names = [];
    for (const row of report.preview) for (const key of Object.keys(row.values)) if (!names.includes(key)) names.push(key);
    const count = reportCount(report);
    return (
        <div className="tbl-report">
            <div>В файле: <b>{report.total_rows}</b> {plural(report.total_rows, "строка", "строки", "строк")}</div>
            <div>{report.dry_run ? "Будет добавлено" : "Добавлено"}: <b>{count}</b></div>
            {issues(report.errors, "Пропущено из-за ошибок", "var(--red)")}
            {issues(report.warnings, "Предупреждения", "var(--text-dim)")}
            {report.dry_run && report.preview.length > 0 && (
                <div className="tbl-report-preview">
                    <table>
                        <thead><tr>{names.map(n => <th key={n}>{n}</th>)}</tr></thead>
                        <tbody>
                            {report.preview.map(r => (
                                <tr key={r.row}>{names.map(n => <td key={n}>{r.values[n] ?? "—"}</td>)}</tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            )}
            {report.dry_run && count > report.preview.length && <div className="tbl-hint">Показаны первые {report.preview.length}.</div>}
        </div>
    );
}
