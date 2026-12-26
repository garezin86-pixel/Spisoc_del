import { useCallback, useState } from "react";
import { COLUMN_TYPES, FORMULA_HINT, MAX_COLUMNS, VISIBILITY, insertColumnRef, newColumnDraft } from "./userTables";
import { CURRENCIES, OPTION_TYPES } from "./columnKinds";

// Общие кирпичики окон «своих таблиц» (этап 7.5): запуск действия с индикатором и ошибкой, редактор колонок,
// выбор доступа.

/** `run(fn)` — выполнить действие: busy на время работы, текст ошибки в error; при ошибке возвращает undefined. */
export function useRun() {
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState(null);
    const run = useCallback(async fn => {
        setBusy(true);
        setError(null);
        try {
            return await fn();
        } catch (e) {
            setError(e.message);
            return undefined;
        } finally {
            setBusy(false);
        }
    }, []);
    return { busy, error, setError, run };
}

/** Колонки новой таблицы: название, тип, для списка — значения по одному в строке. */
// `numericColumns` — числовые колонки таблицы для подсказок в формуле (только когда в `types` есть формула).
export function ColumnsEditor({ drafts, onChange, types = COLUMN_TYPES, disabled = false, max = MAX_COLUMNS, numericColumns = [] }) {
    const update = (i, patch) => onChange(drafts.map((d, j) => (j === i ? { ...d, ...patch } : d)));
    return (
        <div className="tbl-cols-editor">
            {drafts.map((d, i) => (
                <div key={i} className="tbl-col-row">
                    <input
                        className="form-input" aria-label={`Название колонки ${i + 1}`} placeholder="Название" value={d.name}
                        maxLength={100} disabled={disabled} onChange={e => update(i, { name: e.target.value })}
                    />
                    <select
                        className="form-input" aria-label={`Тип колонки ${i + 1}`} value={d.data_type} disabled={disabled}
                        onChange={e => update(i, { data_type: e.target.value })}
                    >
                        {types.map(t => <option key={t.value} value={t.value}>{t.label}</option>)}
                    </select>
                    <button
                        type="button" className="btn btn-ghost btn-sm" aria-label={`Убрать колонку ${i + 1}`} disabled={disabled}
                        onClick={() => onChange(drafts.filter((_, j) => j !== i))}
                    >
                        ✕
                    </button>
                    {OPTION_TYPES.includes(d.data_type) && (
                        <textarea
                            className="form-input tbl-col-options" aria-label={`Значения списка ${i + 1}`} rows={3} disabled={disabled}
                            placeholder="Значения: по одному в строке" value={d.optionsText} onChange={e => update(i, { optionsText: e.target.value })}
                        />
                    )}
                    {d.data_type === "money" && (
                        <select className="form-input tbl-group-op" aria-label={`Валюта колонки ${i + 1}`} value={d.currency || "UAH"} disabled={disabled} onChange={e => update(i, { currency: e.target.value })}>
                            {CURRENCIES.map(c => <option key={c} value={c}>{c}</option>)}
                        </select>
                    )}
                    {d.data_type === "formula" && (
                        <div className="tbl-formula-edit">
                            <input
                                className="form-input" aria-label={`Формула колонки ${i + 1}`} placeholder="{Цена} * {Количество}" value={d.formula ?? ""}
                                maxLength={500} disabled={disabled} onChange={e => update(i, { formula: e.target.value })}
                            />
                            {numericColumns.length > 0 && (
                                <div className="tbl-formula-chips" aria-label="Вставить колонку в формулу">
                                    {numericColumns.map(c => (
                                        <button
                                            key={c.id ?? c.name} type="button" className="btn btn-ghost btn-sm" disabled={disabled}
                                            onClick={() => update(i, { formula: insertColumnRef(d.formula ?? "", c.name) })}
                                        >
                                            {c.name}
                                        </button>
                                    ))}
                                </div>
                            )}
                            <div className="tbl-hint">{FORMULA_HINT}</div>
                        </div>
                    )}
                </div>
            ))}
            <div>
                <button
                    type="button" className="btn btn-ghost btn-sm" disabled={disabled || drafts.length >= max}
                    onClick={() => onChange([...drafts, newColumnDraft()])}
                >
                    + Колонка
                </button>
                {drafts.length >= max && <span className="tbl-hint"> Больше добавить нельзя: лимит {max === MAX_COLUMNS ? MAX_COLUMNS : "достигнут"}</span>}
            </div>
        </div>
    );
}

/** Кто видит таблицу. */
export function VisibilitySelect({ value, onChange, disabled = false, id }) {
    return (
        <select id={id} className="form-input" value={value} disabled={disabled} onChange={e => onChange(e.target.value)}>
            {VISIBILITY.map(v => <option key={v.value} value={v.value}>{v.label}</option>)}
        </select>
    );
}
