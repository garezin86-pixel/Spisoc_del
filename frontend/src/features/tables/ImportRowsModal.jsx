import { useState } from "react";
import { Modal } from "../../components/Modal";
import { plural } from "../../constants/crm";
import { ImportReport } from "./ImportReport";
import { useRun } from "./modalKit";
import { importColumns, importRows } from "./tablesApi";
import {
    NO_COLUMN, initialMapping, mappingPayload, typeLabel, usedFileColumn, validateImportFile, validateMapping,
} from "./userTables";

const shorten = (text, max = 28) => (text.length > max ? `${text.slice(0, max - 1)}…` : text);

// Импорт строк из .csv/.xlsx в открытую таблицу: файл → сопоставление колонок (подсказка сервера) → предпросмотр →
// импорт → отчёт. Строки добавляются одной транзакцией: либо все, либо ни одной.
export function ImportRowsModal({ token, table, onClose, onImported }) {
    const [step, setStep] = useState("file"); // file | map | preview | done
    const [file, setFile] = useState(null);
    const [info, setInfo] = useState(null);
    const [mapping, setMapping] = useState({});
    const [report, setReport] = useState(null);
    const { busy, error, setError, run } = useRun();

    const chooseFile = async e => {
        const picked = e.target.files?.[0];
        e.target.value = "";
        if (!picked) return;
        const problem = validateImportFile(picked);
        if (problem) { setError(problem); return; }
        const res = await run(() => importColumns(token, table.id, picked));
        if (!res) return;
        setFile(picked);
        setInfo(res);
        setMapping(initialMapping(res.suggested_mapping));
        setStep("map");
    };

    const send = async dryRun => {
        const problem = validateMapping(mapping);
        if (problem) { setError(problem); return; }
        const res = await run(() => importRows(token, table.id, file, { mapping: JSON.stringify(mappingPayload(mapping)), dryRun }));
        if (!res) return;
        setReport(res);
        setStep(dryRun ? "preview" : "done");
        if (!dryRun) onImported?.(res);
    };

    return (
        <Modal title={`Импорт в «${table.name}»`} onClose={onClose} width={720}>
            {error && <div className="alert" role="alert" style={{ marginBottom: 10 }}>{error}</div>}

            {step === "file" && (
                <div>
                    <p className="tbl-modal-text">
                        Загрузите файл .csv или .xlsx: первая строка — заголовки. Строки добавятся в конец таблицы. До 5000 строк и 5 МБ за раз.
                    </p>
                    <input type="file" accept=".csv,.xlsx" aria-label="Файл" onChange={chooseFile} disabled={busy} />
                    {busy && <div className="tbl-hint">⏳ Читаю файл…</div>}
                </div>
            )}

            {step === "map" && info && (
                <div>
                    <div className="tbl-modal-text">
                        Файл <b>{file?.name}</b>: {info.total_rows} {plural(info.total_rows, "строка", "строки", "строк")}. Выберите, из какой колонки файла брать значения.
                    </div>
                    {(info.table_columns ?? []).map(c => (
                        <div key={c.key} className="form-group tbl-map-row">
                            <label className="form-label" htmlFor={`tbl-map-${c.key}`}>
                                {c.name} <span className="tbl-hint">({typeLabel(c.data_type)})</span>
                            </label>
                            {c.importable ? (
                                <select
                                    id={`tbl-map-${c.key}`} className="form-input" value={mapping[c.key] ?? NO_COLUMN}
                                    onChange={e => setMapping(m => ({ ...m, [c.key]: e.target.value }))}
                                >
                                    <option value={NO_COLUMN}>— не импортировать —</option>
                                    {info.columns.map(f => (
                                        <option key={f.index} value={String(f.index)} disabled={usedFileColumn(mapping, c.key, f.index)}>
                                            {shorten(f.header)}{f.samples.length ? ` (${f.samples.slice(0, 2).map(v => shorten(v, 18)).join(", ")})` : ""}
                                        </option>
                                    ))}
                                </select>
                            ) : (
                                <div className="tbl-hint">Связь с записью CRM: из файла не заполняется</div>
                            )}
                        </div>
                    ))}
                    <div className="tbl-modal-actions">
                        <button type="button" className="btn btn-ghost" onClick={() => { setStep("file"); setError(null); }}>Назад</button>
                        <button type="button" className="btn btn-primary" disabled={busy} onClick={() => send(true)}>{busy ? "Проверяю…" : "Предпросмотр"}</button>
                    </div>
                </div>
            )}

            {step === "preview" && report && (
                <div>
                    <ImportReport report={report} />
                    <div className="tbl-modal-actions">
                        <button type="button" className="btn btn-ghost" onClick={() => setStep("map")}>Назад</button>
                        <button type="button" className="btn btn-primary" disabled={busy || report.to_create === 0} onClick={() => send(false)}>
                            {busy ? "Импортирую…" : "Импортировать"}
                        </button>
                    </div>
                </div>
            )}

            {step === "done" && report && (
                <div>
                    <ImportReport report={report} />
                    <div className="tbl-modal-actions">
                        <button type="button" className="btn btn-primary" onClick={onClose}>Готово</button>
                    </div>
                </div>
            )}
        </Modal>
    );
}
