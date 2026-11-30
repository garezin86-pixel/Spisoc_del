import { useState } from "react";
import { Modal } from "../../components/Modal";
import { plural } from "../../constants/crm";
import { ImportReport } from "./ImportReport";
import { VisibilitySelect, useRun } from "./modalKit";
import { createFromFile, fromFileColumns } from "./tablesApi";
import {
    FILE_COLUMN_TYPES, draftsFromFile, fileSpecsPayload, validateFileSpecs, validateImportFile, validateTableName,
} from "./userTables";

const shorten = (text, max = 28) => (text.length > max ? `${text.slice(0, max - 1)}…` : text);

// Создание таблицы из .csv/.xlsx: файл → выбор колонок и типов → предпросмотр → создание → отчёт.
export function FromFileModal({ token, onClose, onCreated }) {
    const [step, setStep] = useState("file"); // file | columns | preview | done
    const [file, setFile] = useState(null);
    const [info, setInfo] = useState(null);
    const [name, setName] = useState("");
    const [visibility, setVisibility] = useState("shared");
    const [drafts, setDrafts] = useState([]);
    const [report, setReport] = useState(null);
    const { busy, error, setError, run } = useRun();

    const update = (i, patch) => setDrafts(list => list.map((d, j) => (j === i ? { ...d, ...patch } : d)));

    const chooseFile = async e => {
        const picked = e.target.files?.[0];
        e.target.value = "";
        if (!picked) return;
        const problem = validateImportFile(picked);
        if (problem) { setError(problem); return; }
        const res = await run(() => fromFileColumns(token, picked));
        if (!res) return;
        setFile(picked);
        setInfo(res);
        setDrafts(draftsFromFile(res.columns));
        setName(picked.name.replace(/\.(csv|xlsx)$/i, "").slice(0, 100));
        setStep("columns");
    };

    const send = async dryRun => {
        const problem = validateTableName(name) ?? validateFileSpecs(drafts);
        if (problem) { setError(problem); return; }
        const res = await run(() => createFromFile(token, file, {
            name: name.trim(), visibility, columns: JSON.stringify(fileSpecsPayload(drafts)), dryRun,
        }));
        if (!res) return;
        setReport(res);
        setStep(dryRun ? "preview" : "done");
        if (!dryRun && res.table) onCreated?.(res.table);
    };

    return (
        <Modal title="Таблица из файла" onClose={onClose} width={720}>
            {error && <div className="alert" role="alert" style={{ marginBottom: 10 }}>{error}</div>}

            {step === "file" && (
                <div>
                    <p className="tbl-modal-text">
                        Загрузите файл .csv или .xlsx: первая строка — заголовки колонок. Дальше можно выбрать, какие колонки взять и каким типом
                        их хранить. До 5000 строк и 5 МБ за раз.
                    </p>
                    <input type="file" accept=".csv,.xlsx" aria-label="Файл" onChange={chooseFile} disabled={busy} />
                    {busy && <div className="tbl-hint">⏳ Читаю файл…</div>}
                </div>
            )}

            {step === "columns" && info && (
                <div>
                    <div className="tbl-modal-text">
                        Файл <b>{file?.name}</b>: {info.total_rows} {plural(info.total_rows, "строка", "строки", "строк")}.
                    </div>
                    <div className="form-group">
                        <label className="form-label" htmlFor="tbl-ff-name">Название таблицы</label>
                        <input id="tbl-ff-name" className="form-input" value={name} maxLength={100} onChange={e => setName(e.target.value)} />
                    </div>
                    <div className="form-group">
                        <label className="form-label" htmlFor="tbl-ff-vis">Кто видит</label>
                        <VisibilitySelect id="tbl-ff-vis" value={visibility} onChange={setVisibility} />
                        {visibility === "restricted" && <div className="tbl-hint">Участников можно добавить в настройках таблицы.</div>}
                    </div>
                    <div className="form-label">Колонки</div>
                    <div className="tbl-ff-list">
                        {drafts.map((d, i) => (
                            <div key={d.index} className={`tbl-ff-row${d.include ? "" : " is-off"}`}>
                                <label className="tbl-ff-use">
                                    <input type="checkbox" checked={d.include} aria-label={`Взять колонку «${d.header}»`} onChange={e => update(i, { include: e.target.checked })} />
                                </label>
                                <input
                                    className="form-input" aria-label={`Название колонки «${d.header}»`} value={d.name} maxLength={100}
                                    disabled={!d.include} onChange={e => update(i, { name: e.target.value })}
                                />
                                <select
                                    className="form-input" aria-label={`Тип колонки «${d.header}»`} value={d.data_type}
                                    disabled={!d.include} onChange={e => update(i, { data_type: e.target.value })}
                                >
                                    {FILE_COLUMN_TYPES.map(t => <option key={t.value} value={t.value}>{t.label}</option>)}
                                </select>
                                <div className="tbl-ff-samples" title={d.samples.join(", ")}>{d.samples.slice(0, 3).map(s => shorten(s, 18)).join(", ") || "—"}</div>
                                {d.include && d.data_type === "select" && (
                                    <textarea
                                        className="form-input tbl-col-options" aria-label={`Значения списка «${d.header}»`} rows={3}
                                        placeholder="Значения: по одному в строке" value={d.optionsText} onChange={e => update(i, { optionsText: e.target.value })}
                                    />
                                )}
                            </div>
                        ))}
                    </div>
                    <div className="tbl-hint">Тип подсказан по значениям; если подходит не всё, берётся «Текст» — без потерь. Тип потом не меняется.</div>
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
                        <button type="button" className="btn btn-ghost" onClick={() => setStep("columns")}>Назад</button>
                        <button type="button" className="btn btn-primary" disabled={busy || report.to_create === 0} onClick={() => send(false)}>
                            {busy ? "Создаю…" : "Создать таблицу"}
                        </button>
                    </div>
                </div>
            )}

            {step === "done" && report && (
                <div>
                    <div className="tbl-modal-text">Таблица <b>{report.table?.name ?? name}</b> создана.</div>
                    <ImportReport report={report} />
                    <div className="tbl-modal-actions">
                        <button type="button" className="btn btn-primary" onClick={onClose}>Готово</button>
                    </div>
                </div>
            )}
        </Modal>
    );
}
