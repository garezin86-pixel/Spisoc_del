import { useRef } from "react";
import { FUNCTION_GROUPS, RULES, currentCall } from "./formulaHelp";
import { MAX_FORMULA_LENGTH, formulaSuggestions, insertColumnRef, referencableColumns } from "./userTables";

// Поле формулы с подсказками: пока печатают «{Це» или «CON», предлагаются колонки и функции; иначе — все колонки.
// Под полем — подсказка по функции, внутри которой сейчас курсор в конце формулы, и разворачиваемая справка.
// Ошибку с позицией показывает сервер при сохранении.
export function FormulaInput({ value, onChange, columns, label, disabled = false }) {
    const input = useRef(null);
    const typed = formulaSuggestions(value, columns);
    const items = typed.length
        ? typed
        : referencableColumns(columns).map(c => ({ label: `{${c.name}}`, value: insertColumnRef(value ?? "", c.name) }));
    const call = currentCall(value);
    const pick = next => { onChange(next); input.current?.focus(); };
    // пустое поле заполняется примером целиком, в начатую формулу вставляется только вызов функции
    const insert = item => pick(String(value ?? "").trim() ? `${value}${/[\s(]$/.test(value) ? "" : " "}${item.name}(` : item.example);
    return (
        <div className="tbl-formula-edit">
            <input
                ref={input} className="form-input" aria-label={label} placeholder="{Цена} * {Количество}" value={value ?? ""}
                maxLength={MAX_FORMULA_LENGTH} disabled={disabled} spellCheck={false} onChange={e => onChange(e.target.value)}
                onKeyDown={e => { if (e.key === "Tab" && typed.length && !e.shiftKey) { e.preventDefault(); onChange(typed[0].value); } }}
            />
            {items.length > 0 && (
                <div className="tbl-formula-chips" aria-label="Подсказки формулы">
                    {items.slice(0, 20).map(item => (
                        <button key={item.label} type="button" className="btn btn-ghost btn-sm" disabled={disabled} onClick={() => pick(item.value)}>{item.label}</button>
                    ))}
                </div>
            )}
            {call && (
                <div className="tbl-hint" role="status">
                    <strong>{call.signature}</strong> — {call.text}{call.argument > 0 ? ` Сейчас аргумент ${call.argument + 1}.` : ""}
                </div>
            )}
            <details className="tbl-formula-help">
                <summary>Справка: функции и примеры</summary>
                <ul className="tbl-help-rules">
                    {RULES.map(rule => <li key={rule}>{rule}</li>)}
                </ul>
                {FUNCTION_GROUPS.map(group => (
                    <div key={group.title}>
                        <div className="form-label">{group.title}</div>
                        <ul className="tbl-help-list">
                            {group.items.map(item => (
                                <li key={item.name}>
                                    <button type="button" className="btn btn-ghost btn-sm" disabled={disabled} title="Вставить" onClick={() => insert(item)}>{item.name}</button>
                                    <div className="tbl-hint">
                                        <code>{item.signature}</code> · по-русски {item.ru}. {item.text}
                                        <br />Пример: <code>{item.example}</code>
                                    </div>
                                </li>
                            ))}
                        </ul>
                    </div>
                ))}
            </details>
        </div>
    );
}
