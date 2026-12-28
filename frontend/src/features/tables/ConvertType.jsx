import { useState } from "react";
import { CURRENCIES } from "./columnKinds";
import { COLUMN_TYPES, parseOptions } from "./userTables";

const FIXED = ["client", "deal", "user", "formula", "relation", "lookup"]; // связи и формулы не преобразуются

// Смена типа колонки в два шага: «Проверить» ничего не меняет и показывает, что не преобразуется.
export function ConvertType({ column, busy, onConvert }) {
    const [type, setType] = useState("");
    const [options, setOptions] = useState("");
    const [currency, setCurrency] = useState("UAH");
    const [report, setReport] = useState(null);
    const [error, setError] = useState(null);
    const [working, setWorking] = useState(false);
    if (FIXED.includes(column.data_type)) return null;

    const send = async dryRun => {
        setWorking(true);
        setError(null);
        try {
            const listed = parseOptions(options);
            const result = await onConvert(column, {
                data_type: type, dry_run: dryRun, confirm_loss: !dryRun,
                ...(["select", "multiselect"].includes(type) && listed.length ? { options: listed } : {}),
                ...(type === "money" ? { currency } : {}),
            });
            if (dryRun) setReport(result);
            else { setReport(null); setType(""); }
        } catch (e) {
            setError(e.message);
        } finally {
            setWorking(false);
        }
    };
    const change = update => { update(); setReport(null); setError(null); };

    return (
        <div className="tbl-rule-row">
            <select className="form-input tbl-group-op" aria-label={`Новый тип колонки «${column.name}»`} value={type} disabled={busy || working} onChange={e => change(() => setType(e.target.value))}>
                <option value="">сменить тип…</option>
                {COLUMN_TYPES.filter(t => !FIXED.includes(t.value) && t.value !== column.data_type).map(t => <option key={t.value} value={t.value}>{t.label}</option>)}
            </select>
            {["select", "multiselect"].includes(type) && (
                <textarea className="form-input tbl-col-options" rows={3} aria-label="Значения нового списка" placeholder="Значения по одному в строке; пусто — взять из колонки" value={options} onChange={e => change(() => setOptions(e.target.value))} />
            )}
            {type === "money" && (
                <select className="form-input tbl-group-op" aria-label="Валюта" value={currency} onChange={e => change(() => setCurrency(e.target.value))}>
                    {CURRENCIES.map(c => <option key={c} value={c}>{c}</option>)}
                </select>
            )}
            {type && !report && <button type="button" className="btn btn-ghost btn-sm" disabled={busy || working} onClick={() => send(true)}>Проверить</button>}
            {error && <div className="alert" role="alert">{error}</div>}
            {report && (
                <div className="tbl-hint" role="status">
                    Преобразуется: {report.converted} из {report.total}.
                    {report.failed > 0 && ` Будут очищены или искажены: ${report.failed}, например ${report.examples.map(x => `«${x.value}» (стр. ${x.row_id})`).join(", ")}.`}
                    {report.resets.length > 0 && ` Снимутся настройки: ${report.resets.join(", ")}.`}{" "}
                    <button type="button" className={`btn btn-sm ${report.failed ? "btn-ghost" : "btn-primary"}`} disabled={busy || working} onClick={() => send(false)}>
                        {report.failed ? "Сменить тип и потерять значения" : "Сменить тип"}
                    </button>
                </div>
            )}
        </div>
    );
}
