import { useRef, useState } from "react";
import { cellDraft, editorKind } from "./cellEdit";

// Редактор одной ячейки. Enter сохраняет и идёт вниз, Tab — вправо, Esc отменяет, уход из ячейки сохраняет.
// Для списков значение сохраняется сразу при выборе. Неверное значение не закрывает редактор: рядом пишется причина.
// Флажок редактора не имеет — он переключается прямо в сетке.
export function CellEditor({ column, value, users, initialText, onCommit, onCancel }) {
    const kind = editorKind(column);
    const [draft, setDraft] = useState(initialText ?? cellDraft(value, column));
    const [error, setError] = useState(null);
    const doneRef = useRef(false); // сохранение и отмена срабатывают один раз: Enter тоже вызывает blur (синхронно, ещё внутри onCommit)
    const focusedRef = useRef(false);

    const commit = (raw, how) => {
        if (doneRef.current) return;
        doneRef.current = true; // до onCommit: он возвращает фокус сетке, а это вызывает blur и повторное сохранение
        const result = onCommit(raw, how);
        if (result && result.ok === false) { doneRef.current = false; setError(result.error); }
    };
    const cancel = () => {
        if (doneRef.current) return;
        doneRef.current = true;
        onCancel();
    };
    const onKeyDown = e => {
        // Ctrl+D при открытом редакторе — не повод открывать окно закладки браузера
        if ((e.ctrlKey || e.metaKey) && e.code === "KeyD") e.preventDefault();
        else if (e.key === "Enter") { e.preventDefault(); commit(draft, "enter"); }
        else if (e.key === "Tab") { e.preventDefault(); commit(draft, e.shiftKey ? "shift-tab" : "tab"); }
        else if (e.key === "Escape") { e.preventDefault(); cancel(); }
    };
    const focus = el => {
        if (!el || focusedRef.current) return;
        focusedRef.current = true;
        el.focus();
        try {
            // начали с нажатия клавиши — текст дописываем; начали с Enter или двойного щелчка — выделяем всё
            if (initialText !== undefined) el.setSelectionRange(el.value.length, el.value.length);
            else el.select();
        } catch {
            /* у полей даты выделять текст нельзя */
        }
    };

    let input;
    if (kind === "select" || kind === "user") {
        const options = kind === "user"
            ? users.map(u => ({ value: String(u.id), label: u.username }))
            : (column.options ?? []).map(o => ({ value: o, label: o }));
        input = (
            <select
                ref={focus} className="tbl-editor" aria-label={column.label} value={draft}
                onChange={e => { setDraft(e.target.value); commit(e.target.value, "enter"); }}
                onKeyDown={onKeyDown} onBlur={cancel}
            >
                <option value="">{kind === "user" ? "— не назначен —" : "— пусто —"}</option>
                {options.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
        );
    } else if (kind === "multiselect") {
        input = (
            <select
                multiple ref={focus} className="tbl-editor" aria-label={column.label} value={Array.isArray(draft) ? draft : []}
                size={Math.min(6, (column.options ?? []).length || 1)}
                onChange={e => setDraft([...e.target.selectedOptions].map(o => o.value))}
                onKeyDown={onKeyDown} onBlur={() => commit(draft, "blur")}
            >
                {(column.options ?? []).map(o => <option key={o} value={o}>{o}</option>)}
            </select>
        );
    } else if (kind === "textarea") {
        input = (
            <textarea
                ref={focus} className="tbl-editor" aria-label={column.label} value={draft} rows={5} maxLength={10000}
                onChange={e => { setDraft(e.target.value); setError(null); }}
                // Enter — новая строка; сохраняют Ctrl+Enter, Tab и уход из ячейки
                onKeyDown={e => { if (e.key !== "Enter" || e.ctrlKey || e.metaKey) onKeyDown(e); else e.stopPropagation(); }}
                onBlur={() => commit(draft, "blur")}
            />
        );
    } else {
        input = (
            <input
                ref={focus} className="tbl-editor" aria-label={column.label} value={draft}
                type={kind === "date" ? "date" : kind === "datetime" ? "datetime-local" : "text"} inputMode={kind === "number" ? "decimal" : kind === "id" ? "numeric" : undefined}
                onChange={e => { setDraft(e.target.value); setError(null); }}
                onKeyDown={onKeyDown} onBlur={() => commit(draft, "blur")}
            />
        );
    }

    return (
        <div className="tbl-editor-wrap">
            {input}
            {error && <div className="tbl-editor-error" role="alert">{error}</div>}
        </div>
    );
}
