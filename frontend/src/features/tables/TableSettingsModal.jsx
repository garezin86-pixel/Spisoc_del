import { useCallback, useEffect, useState } from "react";
import { Modal } from "../../components/Modal";
import { ColumnsEditor, VisibilitySelect, useRun } from "./modalKit";
import { convertUserColumn,
    addUserColumn, deleteUserColumn, deleteUserTable, getMembers, getUserTable, setMembers as saveMembers, updateUserColumn,
    updateUserTable,
} from "./tablesApi";
import {
    COLUMN_TYPES_WITH_FORMULA, MAX_MEMBERS, addableUsers, columnsPayload, membersPayload, moveColumnRequests,
    DEFAULT_TYPES, REQUIRED_TYPES, UNIQUE_TYPES, newColumnDraft, optionsText, parseOptions, referencableColumns, rulesDraft, rulesPatch, typeLabel, validateColumns,
    validateTableName,
} from "./userTables";
import { RoleSelect, TableGroups } from "./TableAccess";
import { AddRelationColumn } from "./AddRelationColumn";
import { FormulaInput } from "./FormulaInput";
import { CURRENCIES, LENGTH_TYPES, NUMERIC_TYPES, OPTION_TYPES } from "./columnKinds";
import { ConvertType } from "./ConvertType";

const TABS = [["general", "Общее"], ["columns", "Колонки"], ["members", "Участники"]];

// Одна колонка (или своё поле, см. CustomFieldsModal) в списке: название, значения списка, порядок, удаление. Тип не меняется.
export function ColumnRow({ column, first, last, busy, onSave, onMove, onDelete, saveLabel = "Сохранить колонку", onConvert = null, formulaColumns = [] }) {
    const [name, setName] = useState(column.name);
    const [options, setOptions] = useState(optionsText(column.options));
    const [formula, setFormula] = useState(column.formula ?? "");
    useEffect(() => { setName(column.name); setOptions(optionsText(column.options)); setFormula(column.formula ?? ""); }, [column.name, column.options, column.formula]);
    const [rules, setRules] = useState(() => rulesDraft(column));
    useEffect(() => { setRules(rulesDraft(column)); }, [
        column.is_unique, column.min_value, column.max_value, column.is_required, column.default_value,
        column.description, column.max_length, column.check_mode, column.is_locked,
    ]);
    // у своих полей CRM (CustomFieldsModal) этих настроек нет: признак — поле is_unique в ответе сервера
    const hasRules = column.is_unique !== undefined;
    const canCheck = REQUIRED_TYPES.includes(column.data_type);
    const canUnique = UNIQUE_TYPES.includes(column.data_type);
    const setRule = (key, value) => setRules(r => ({ ...r, [key]: value }));
    const checked = hasRules ? rulesPatch(column, rules) : { patch: {} };

    const isSelect = OPTION_TYPES.includes(column.data_type);
    const isFormula = column.data_type === "formula";
    const parsed = parseOptions(options);
    const formulaChanged = isFormula && formula.trim() !== (column.formula ?? "");
    const dirty = name.trim() !== column.name || (isSelect && JSON.stringify(parsed) !== JSON.stringify(column.options ?? [])) || formulaChanged
        || Boolean(checked.error) || Object.keys(checked.patch).length > 0;
    const save = () => {
        const patch = {};
        if (name.trim() !== column.name) patch.name = name.trim();
        if (isSelect && JSON.stringify(parsed) !== JSON.stringify(column.options ?? [])) patch.options = parsed;
        if (formulaChanged) patch.formula = formula.trim();
        Object.assign(patch, checked.patch);
        onSave(column, patch);
    };

    return (
        <div className="tbl-set-col">
            <div className="tbl-set-col-main">
                <input className="form-input" aria-label={`Название колонки «${column.name}»`} value={name} maxLength={100} disabled={busy} onChange={e => setName(e.target.value)} />
                <span className="tbl-hint">{typeLabel(column.data_type)}</span>
                <span className="tbl-picker-move">
                    <button type="button" className="btn btn-ghost btn-sm" aria-label={`Выше: ${column.name}`} disabled={busy || first} onClick={() => onMove(column, -1)}>↑</button>
                    <button type="button" className="btn btn-ghost btn-sm" aria-label={`Ниже: ${column.name}`} disabled={busy || last} onClick={() => onMove(column, 1)}>↓</button>
                </span>
                <button type="button" className="btn btn-ghost btn-sm" aria-label={`Удалить колонку «${column.name}»`} disabled={busy} onClick={() => onDelete(column)}>🗑</button>
            </div>
            {column.data_type === "money" && (
                <label className="tbl-hint">
                    Валюта{" "}
                    <select className="form-input tbl-group-op" value={column.currency ?? "UAH"} disabled={busy} onChange={e => onSave(column, { currency: e.target.value })}>
                        {CURRENCIES.map(c => <option key={c} value={c}>{c}</option>)}
                    </select>
                </label>
            )}
            {onConvert && <ConvertType column={column} busy={busy} onConvert={onConvert} />}
            {isSelect && (
                <textarea
                    className="form-input tbl-col-options" aria-label={`Значения списка «${column.name}»`} rows={3} disabled={busy}
                    placeholder="Значения: по одному в строке" value={options} onChange={e => setOptions(e.target.value)}
                />
            )}
            {hasRules && (
                <div className="tbl-rule-row">
                    <input
                        className="form-input" placeholder="Описание (подсказка в заголовке)" maxLength={500} value={rules.description} disabled={busy}
                        aria-label={`Описание колонки «${column.name}»`} onChange={e => setRule("description", e.target.value)}
                    />
                    <label className="tbl-hint">
                        <input type="checkbox" checked={rules.locked} disabled={busy} onChange={e => setRule("locked", e.target.checked)} />
                        {" "}Правят только управляющие
                    </label>
                    {canCheck && (
                        <>
                            <label className="tbl-hint">
                                <input type="checkbox" checked={rules.required} disabled={busy} onChange={e => setRule("required", e.target.checked)} />
                                {" "}Обязательная
                            </label>
                            {canUnique && (
                            <label className="tbl-hint">
                                <input type="checkbox" checked={rules.unique} disabled={busy} onChange={e => setRule("unique", e.target.checked)} />
                                {" "}Запретить повторы
                            </label>
                            )}
                        </>
                    )}
                    {NUMERIC_TYPES.includes(column.data_type) && [["min", "от"], ["max", "до"]].map(([key, label]) => (
                        <input
                            key={key} className="form-input" inputMode="decimal" placeholder={label} value={rules[key]} disabled={busy}
                            aria-label={`Допустимое значение ${label} в колонке «${column.name}»`} style={{ maxWidth: 110 }}
                            onChange={e => setRule(key, e.target.value)}
                        />
                    ))}
                    {LENGTH_TYPES.includes(column.data_type) && (
                        <input
                            className="form-input" inputMode="numeric" placeholder="макс. длина" value={rules.maxLength} disabled={busy}
                            aria-label={`Максимальная длина в колонке «${column.name}»`} style={{ maxWidth: 130 }}
                            onChange={e => setRule("maxLength", e.target.value)}
                        />
                    )}
                    {DEFAULT_TYPES.includes(column.data_type) && (column.data_type === "select" || column.data_type === "boolean" ? (
                        <select
                            className="form-input" value={rules.defaultValue} disabled={busy} style={{ width: "auto" }}
                            aria-label={`Значение по умолчанию в колонке «${column.name}»`} onChange={e => setRule("defaultValue", e.target.value)}
                        >
                            <option value="">без значения по умолчанию</option>
                            {(column.data_type === "boolean" ? [["true", "да"], ["false", "нет"]] : (column.options ?? []).map(o => [o, o])).map(([value, label]) => (
                                <option key={value} value={value}>{label}</option>
                            ))}
                        </select>
                    ) : (
                        <input
                            className="form-input" type={column.data_type === "date" ? "date" : "text"} placeholder="по умолчанию" value={rules.defaultValue}
                            disabled={busy} aria-label={`Значение по умолчанию в колонке «${column.name}»`} style={{ maxWidth: 170 }}
                            onChange={e => setRule("defaultValue", e.target.value)}
                        />
                    ))}
                    {canCheck && (
                        <select
                            className="form-input" value={rules.checkMode} disabled={busy} style={{ width: "auto" }}
                            aria-label="Что делать при нарушении повторов, диапазона или длины" onChange={e => setRule("checkMode", e.target.value)}
                        >
                            <option value="block">нарушения запрещать</option>
                            <option value="warn">только предупреждать</option>
                        </select>
                    )}
                    {checked.error && <span className="tbl-hint" role="alert">{checked.error}</span>}
                </div>
            )}
            {isFormula && (
                <FormulaInput
                    value={formula} onChange={setFormula} disabled={busy} label={`Формула колонки «${column.name}»`}
                    columns={formulaColumns.filter(c => c.id !== column.id)}
                />
            )}
            {dirty && <div><button type="button" className="btn btn-primary btn-sm" disabled={busy || Boolean(checked.error)} onClick={save}>{saveLabel}</button></div>}
        </div>
    );
}

// Настройки своей таблицы (для тех, кто ею управляет): название и доступ, колонки, участники, удаление.
// onChanged — что-то изменилось (перечитать колонки и список таблиц); onDeleted — таблицу удалили.
export function TableSettingsModal({ token, tableId, users = [], canAssignOwner = false, onClose, onChanged, onDeleted }) {
    const [tab, setTab] = useState("general");
    const [table, setTable] = useState(null);
    const [loadError, setLoadError] = useState(null);
    const { busy, error, setError, run } = useRun();

    const reload = useCallback(async () => {
        const fresh = await getUserTable(token, tableId);
        setTable(fresh);
        return fresh;
    }, [token, tableId]);

    useEffect(() => {
        let cancelled = false;
        getUserTable(token, tableId)
            .then(t => { if (!cancelled) setTable(t); })
            .catch(e => { if (!cancelled) setLoadError(e.message); });
        return () => { cancelled = true; };
    }, [token, tableId]);

    // после любого изменения: свежая карточка таблицы и сигнал наружу
    const changed = async () => { await reload(); onChanged?.(); };

    return (
        <Modal title={table ? `Настройки: ${table.name}` : "Настройки таблицы"} onClose={onClose} width={680}>
            {loadError && <div className="alert" role="alert">{loadError}</div>}
            {!table && !loadError && <div className="tbl-status">Загрузка…</div>}
            {table && (
                <div>
                    <div className="tbl-tabs" role="tablist">
                        {TABS.map(([key, label]) => (
                            <button
                                key={key} type="button" role="tab" aria-selected={tab === key}
                                className={`btn btn-sm ${tab === key ? "btn-primary" : "btn-ghost"}`} onClick={() => { setTab(key); setError(null); }}
                            >
                                {label}
                            </button>
                        ))}
                    </div>
                    {error && <div className="alert" role="alert" style={{ margin: "10px 0" }}>{error}</div>}
                    {tab === "general" && (
                        <GeneralTab
                            table={table} users={users} canAssignOwner={canAssignOwner} busy={busy} run={run} setError={setError}
                            token={token} onSaved={changed} onDeleted={() => { onDeleted?.(); onClose(); }}
                        />
                    )}
                    {tab === "columns" && <ColumnsTab table={table} busy={busy} run={run} setError={setError} token={token} onSaved={changed} />}
                    {tab === "members" && <MembersTab table={table} users={users} busy={busy} run={run} token={token} onSaved={onChanged} />}
                </div>
            )}
        </Modal>
    );
}

function GeneralTab({ table, users, canAssignOwner, busy, run, setError, token, onSaved, onDeleted }) {
    const [name, setName] = useState(table.name);
    const [description, setDescription] = useState(table.description ?? "");
    const [visibility, setVisibility] = useState(table.visibility);
    const [ownerId, setOwnerId] = useState(table.owner_id ?? "");

    const patch = {};
    if (name.trim() !== table.name) patch.name = name.trim();
    if (description.trim() !== (table.description ?? "")) patch.description = description.trim();
    if (visibility !== table.visibility) patch.visibility = visibility;
    if (canAssignOwner && ownerId !== "" && Number(ownerId) !== table.owner_id) patch.owner_id = Number(ownerId);
    const dirty = Object.keys(patch).length > 0;

    const save = async e => {
        e.preventDefault();
        const problem = validateTableName(name);
        if (problem) { setError(problem); return; }
        const done = await run(async () => { await updateUserTable(token, table.id, patch); return true; });
        if (done) await onSaved();
    };
    const remove = async () => {
        if (!window.confirm(`Удалить таблицу «${table.name}»? Строки и колонки перестанут быть видны всем.`)) return;
        const done = await run(async () => { await deleteUserTable(token, table.id); return true; });
        if (done) onDeleted();
    };

    return (
        <form onSubmit={save} noValidate>
            <div className="form-group">
                <label className="form-label" htmlFor="tbl-set-name">Название</label>
                <input id="tbl-set-name" className="form-input" value={name} maxLength={100} disabled={busy} onChange={e => setName(e.target.value)} />
            </div>
            <div className="form-group">
                <label className="form-label" htmlFor="tbl-set-desc">Описание</label>
                <textarea id="tbl-set-desc" className="form-input" rows={2} maxLength={500} value={description} disabled={busy} onChange={e => setDescription(e.target.value)} />
            </div>
            <div className="form-group">
                <label className="form-label" htmlFor="tbl-set-vis">Кто видит</label>
                <VisibilitySelect id="tbl-set-vis" value={visibility} onChange={setVisibility} disabled={busy} />
            </div>
            {canAssignOwner && (
                <div className="form-group">
                    <label className="form-label" htmlFor="tbl-set-owner">Владелец</label>
                    <select id="tbl-set-owner" className="form-input" value={ownerId} disabled={busy} onChange={e => setOwnerId(e.target.value)}>
                        {table.owner_id == null && <option value="">— не назначен —</option>}
                        {users.map(u => <option key={u.id} value={u.id}>{u.username}</option>)}
                    </select>
                </div>
            )}
            <div className="tbl-modal-actions tbl-modal-actions-split">
                <button type="button" className="btn btn-danger btn-sm" disabled={busy} onClick={remove}>Удалить таблицу</button>
                <button type="submit" className="btn btn-primary" disabled={busy || !dirty}>{busy ? "Сохраняю…" : "Сохранить"}</button>
            </div>
        </form>
    );
}

function ColumnsTab({ table, busy, run, setError, token, onSaved }) {
    const [drafts, setDrafts] = useState([newColumnDraft()]);
    const columns = [...table.columns].sort((a, b) => a.position - b.position || a.id - b.id);

    const saveColumn = async (column, patch) => {
        const done = await run(async () => { await updateUserColumn(token, table.id, column.id, patch); return true; });
        if (done) await onSaved();
    };
    const moveColumn = async (column, delta) => {
        const requests = moveColumnRequests(table.columns, column.id, delta);
        if (!requests) return;
        const done = await run(async () => {
            for (const r of requests) await updateUserColumn(token, table.id, r.id, { position: r.position });
            return true;
        });
        if (done) await onSaved();
    };
    const removeColumn = async column => {
        if (!window.confirm(`Удалить колонку «${column.name}»? Колонка исчезнет из таблицы.`)) return;
        const done = await run(async () => { await deleteUserColumn(token, table.id, column.id); return true; });
        if (done) await onSaved();
    };
    const addColumns = async () => {
        const filled = drafts.filter(d => d.name.trim());
        if (!filled.length) { setError("Введите название колонки"); return; }
        const taken = columns.map(c => newColumnDraft({ name: c.name, data_type: c.data_type, optionsText: optionsText(c.options), formula: c.formula ?? "" }));
        const problem = validateColumns([...taken, ...filled]);
        if (problem) { setError(problem); return; }
        const done = await run(async () => {
            for (const column of columnsPayload(filled)) await addUserColumn(token, table.id, column);
            return true;
        });
        if (done) { setDrafts([newColumnDraft()]); await onSaved(); }
    };

    return (
        <div>
            {columns.length === 0 && <div className="tbl-hint">Колонок пока нет.</div>}
            {columns.map((c, i) => (
                <ColumnRow key={c.id} formulaColumns={columns} column={c} first={i === 0} last={i === columns.length - 1} busy={busy} onSave={saveColumn} onMove={moveColumn} onDelete={removeColumn}
                    onConvert={async (column, body) => {
                        const report = await convertUserColumn(token, table.id, column.id, body);
                        if (report.applied) await onSaved();
                        return report;
                    }}
                />
            ))}
            <AddRelationColumn token={token} table={table} columns={columns} disabled={busy} onAdded={onSaved} />
            <div className="form-label" style={{ marginTop: 14 }}>Добавить колонки</div>
            <ColumnsEditor
                drafts={drafts} onChange={setDrafts} disabled={busy} types={COLUMN_TYPES_WITH_FORMULA}
                numericColumns={referencableColumns(columns)}
            />
            <div className="tbl-modal-actions">
                <button type="button" className="btn btn-primary" disabled={busy} onClick={addColumns}>Добавить</button>
            </div>
        </div>
    );
}

function MembersTab({ table, users, busy, run, token, onSaved }) {
    const [members, setMembers] = useState(null);
    const [dirty, setDirty] = useState(false);
    const [pick, setPick] = useState("");
    const [loadError, setLoadError] = useState(null);

    useEffect(() => {
        let cancelled = false;
        getMembers(token, table.id)
            .then(list => { if (!cancelled) setMembers(list); })
            .catch(e => { if (!cancelled) setLoadError(e.message); });
        return () => { cancelled = true; };
    }, [token, table.id]);

    if (loadError) return <div className="alert" role="alert">{loadError}</div>;
    if (!members) return <div className="tbl-status">Загрузка…</div>;

    const change = next => { setMembers(next); setDirty(true); };
    const nameOf = m => m.username ?? users.find(u => u.id === m.user_id)?.username ?? `#${m.user_id}`;
    const candidates = addableUsers(users, members, table.owner_id);
    const add = () => {
        const id = Number(pick);
        if (!id || members.length >= MAX_MEMBERS) return;
        change([...members, { user_id: id, username: users.find(u => u.id === id)?.username ?? null, can_edit: true }]);
        setPick("");
    };
    const save = async () => {
        const saved = await run(() => saveMembers(token, table.id, membersPayload(members)));
        if (saved) { setMembers(saved); setDirty(false); onSaved?.(); }
    };

    return (
        <div>
            {table.visibility !== "restricted" && (
                <div className="tbl-hint" style={{ marginBottom: 8 }}>
                    Список участников действует при доступе «Ограниченная». Сейчас таблица «{table.visibility === "shared" ? "общая" : "личная"}», список можно подготовить заранее.
                </div>
            )}
            {members.length === 0 && <div className="tbl-hint">Участников пока нет.</div>}
            <ul className="tbl-members">
                {members.map(m => (
                    <li key={m.user_id}>
                        <span className="tbl-members-name">{nameOf(m)}</span>
                        <RoleSelect entry={m} label={`Роль: ${nameOf(m)}`} disabled={busy} onChange={next => change(members.map(x => (x.user_id === m.user_id ? next : x)))} />
                        <button type="button" className="btn btn-ghost btn-sm" aria-label={`Убрать: ${nameOf(m)}`} disabled={busy} onClick={() => change(members.filter(x => x.user_id !== m.user_id))}>✕</button>
                    </li>
                ))}
            </ul>
            <div className="tbl-members-add">
                <select className="form-input" aria-label="Добавить участника" value={pick} disabled={busy} onChange={e => setPick(e.target.value)}>
                    <option value="">— выберите пользователя —</option>
                    {candidates.map(u => <option key={u.id} value={u.id}>{u.username}</option>)}
                </select>
                <button type="button" className="btn btn-ghost btn-sm" disabled={busy || !pick || members.length >= MAX_MEMBERS} onClick={add}>Добавить</button>
            </div>
            <div className="tbl-hint">Читатель только смотрит, редактор меняет строки, администратор ещё и настраивает таблицу (удалить не может). Владелец, admin и manager видят её всегда.</div>
            <div className="tbl-modal-actions">
                <button type="button" className="btn btn-primary" disabled={busy || !dirty} onClick={save}>{busy ? "Сохраняю…" : "Сохранить список"}</button>
            </div>
            <TableGroups token={token} tableId={table.id} disabled={busy} />
        </div>
    );
}
