import { useEffect, useRef, useState } from "react";
import { CellEditor } from "./CellEditor";
import { cellKey, editorKind, moveSelection, selectionAfterCommit } from "./cellEdit";
import { formatCell, sortDirection } from "./tableLogic";

const NAV_KEYS = ["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Home", "End"];

// Таблица строк: заголовки с сортировкой, значения по типам, выделение ячейки и правка с клавиатуры и мыши.
//  · стрелки/Home/End — перемещение, Enter/F2/двойной щелчок — правка, набор текста — правка с заменой значения,
//    Delete/Backspace — очистить, Пробел/Enter — переключить флажок, Tab — к следующей ячейке и сохранить;
//  · editable(column) решает, можно ли править колонку; onEdit(row, column, raw) → { ok, error? } принимает значение
//    (разбирает и отправляет), а сохранение и откат при ошибке ведёт родитель;
//  · cellErrors и pending — ошибки и ожидание сохранения по ключу строка:колонка;
//  · onDeleteRow(row) — если передан, в конце каждой строки кнопка удаления (свои таблицы, этап 7.5);
//  · onEditingChange(true|false) — открылся или закрылся редактор: пока он открыт, родитель не подменяет строки.
export function DataGrid({
    columns, items, sort, onSort, loading,
    editable = () => false, onEdit = () => ({ ok: true }), cellErrors = {}, pending = {}, users = [], usersById = {},
    onEditingChange, onDeleteRow,
}) {
    const [selected, setSelected] = useState(null);
    const [editing, setEditing] = useState(null); // { r, c, initialText }
    const wrapRef = useRef(null);
    const rowCount = items.length;
    const colCount = columns.length;
    const sel = selected && selected.r < rowCount && selected.c < colCount ? selected : null;

    useEffect(() => {
        if (!sel) return;
        wrapRef.current?.querySelector(`[data-cell="${sel.r}:${sel.c}"]`)?.scrollIntoView({ block: "nearest", inline: "nearest" });
    }, [sel?.r, sel?.c]); // eslint-disable-line react-hooks/exhaustive-deps

    const editorOpen = editing !== null;
    useEffect(() => {
        onEditingChange?.(editorOpen);
    }, [editorOpen]); // eslint-disable-line react-hooks/exhaustive-deps
    useEffect(() => () => onEditingChange?.(false), []); // eslint-disable-line react-hooks/exhaustive-deps

    const startEdit = (r, c, initialText) => {
        const column = columns[c];
        if (!column || !editable(column)) return;
        if (column.type === "boolean") { onEdit(items[r], column, !items[r][column.key]); return; } // флажок переключается сразу
        setEditing({ r, c, initialText });
    };

    const onKeyDown = e => {
        if (editing || e.target !== e.currentTarget) return; // клавиши редактора обрабатывает редактор
        if (!sel) {
            if (rowCount && (NAV_KEYS.includes(e.key) || e.key === "Enter")) { e.preventDefault(); setSelected({ r: 0, c: 0 }); }
            return;
        }
        const column = columns[sel.c];
        if (NAV_KEYS.includes(e.key)) {
            e.preventDefault();
            setSelected(moveSelection(sel, e.key, rowCount, colCount));
        } else if (e.key === "Enter" || e.key === "F2") {
            e.preventDefault();
            startEdit(sel.r, sel.c);
        } else if (e.key === " " && column.type === "boolean") {
            e.preventDefault();
            startEdit(sel.r, sel.c);
        } else if ((e.key === "Delete" || e.key === "Backspace") && editable(column) && column.type !== "boolean") {
            e.preventDefault();
            onEdit(items[sel.r], column, "");
        } else if (e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey && editable(column) && column.type !== "boolean") {
            e.preventDefault();
            const typed = ["text", "number", "id"].includes(editorKind(column)) ? e.key : undefined;
            startEdit(sel.r, sel.c, typed);
        }
    };

    const commit = (raw, how) => {
        const { r, c } = editing;
        const result = onEdit(items[r], columns[c], raw);
        if (result.ok === false) return result; // редактор остаётся открытым и показывает причину
        setEditing(null);
        if (how !== "blur") setSelected(selectionAfterCommit({ r, c }, how, rowCount, colCount));
        wrapRef.current?.focus();
        return { ok: true };
    };
    const cancel = () => {
        setEditing(null);
        wrapRef.current?.focus();
    };

    return (
        <div
            ref={wrapRef} className={`tbl-wrap${loading ? " is-loading" : ""}`} aria-busy={loading}
            tabIndex={0} onKeyDown={onKeyDown} aria-label="Таблица: стрелки перемещают, Enter правит"
        >
            <table className="tbl-grid" role="grid">
                <thead>
                    <tr>
                        {columns.map(c => {
                            const dir = sortDirection(sort, c.key);
                            return (
                                <th
                                    key={c.key} scope="col" className={c.type === "number" ? "tbl-num" : undefined}
                                    aria-sort={dir === "asc" ? "ascending" : dir === "desc" ? "descending" : "none"}
                                >
                                    <button
                                        type="button" className="tbl-th-btn" disabled={!c.sortable} onClick={() => onSort(c.key)}
                                        title={c.sortable ? "Сортировать" : "По этой колонке сортировать нельзя"}
                                    >
                                        <span>{c.label}</span>
                                        {c.linked && <span className="tbl-ro-mark" title="Из связанной записи или расчётная: только чтение">🔒</span>}
                                        {dir && <span className="tbl-sort-mark" aria-hidden="true">{dir === "asc" ? "▲" : "▼"}</span>}
                                    </button>
                                </th>
                            );
                        })}
                        {onDeleteRow && <th scope="col" className="tbl-act-col"><span className="tbl-sr">Действия</span></th>}
                    </tr>
                </thead>
                <tbody>
                    {items.map((row, r) => (
                        <tr key={row._id}>
                            {columns.map((c, ci) => {
                                const value = row[c.key];
                                const text = c.type === "user" && value != null ? (usersById[value] ?? `#${value}`) : formatCell(value, c);
                                const key = cellKey(row._id, c.key);
                                const isSelected = sel?.r === r && sel?.c === ci;
                                const isEditing = editing?.r === r && editing?.c === ci;
                                const classes = [
                                    c.type === "number" ? "tbl-num" : "", c.linked ? "tbl-linked" : "", editable(c) ? "tbl-editable" : "",
                                    isSelected ? "tbl-selected" : "", isEditing ? "tbl-editing" : "",
                                    cellErrors[key] ? "tbl-cell-error" : "", pending[key] ? "tbl-pending" : "",
                                ].filter(Boolean).join(" ");
                                return (
                                    <td
                                        key={c.key} className={classes || undefined} data-cell={`${r}:${ci}`}
                                        aria-selected={isSelected || undefined} title={cellErrors[key] || text || undefined}
                                        onClick={() => { setSelected({ r, c: ci }); if (!isEditing) wrapRef.current?.focus(); }}
                                        onDoubleClick={() => startEdit(r, ci)}
                                    >
                                        {isEditing ? (
                                            <CellEditor
                                                column={c} value={value} users={users} initialText={editing.initialText}
                                                onCommit={commit} onCancel={cancel}
                                            />
                                        ) : (text || <span className="tbl-empty">—</span>)}
                                    </td>
                                );
                            })}
                            {onDeleteRow && (
                                <td className="tbl-act-col">
                                    <button type="button" className="btn btn-ghost btn-sm" aria-label={`Удалить строку ${row._id}`} title="Удалить строку" onClick={() => onDeleteRow(row)}>🗑</button>
                                </td>
                            )}
                        </tr>
                    ))}
                </tbody>
            </table>
        </div>
    );
}
