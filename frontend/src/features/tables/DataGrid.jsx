import { useEffect, useMemo, useRef, useState } from "react";
import { CellEditor } from "./CellEditor";
import { linkHref } from "./columnKinds";
import { cellKey, editorKind, moveSelection, selectionAfterCommit } from "./cellEdit";
import { toClipboardText } from "./clipboard";
import { inRect, rangeToMatrix, rectCells, selectionRect } from "./paste";
import { rowStyler, todayNumber } from "./conditional";
import { ColumnMenu } from "./ColumnMenu";
import { aggregateFor } from "./columnAggregates";
import { aggregateOfItem, buildMenuItems } from "./columnMenuItems";
import { FILL_PALETTE, AGGREGATES, fillCells, fillClass, isSummable, totalCellText } from "./layout";
import { formatCell, sortDirection, sortPosition } from "./tableLogic";

const NAV_KEYS = ["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Home", "End"];
const ARROW_KEYS = NAV_KEYS.slice(0, 4);
const DEFAULT_COL_WIDTH = 160; // колонка без сохранённой ширины, когда у остальных она уже задана

// Таблица строк: заголовки с сортировкой, значения по типам, выделение ячейки и правка с клавиатуры и мыши.
//  · стрелки/Home/End — перемещение, Enter/F2/двойной щелчок — правка, набор текста — правка с заменой значения,
//    Delete/Backspace — очистить, Пробел/Enter — переключить флажок, Tab — к следующей ячейке и сохранить;
//  · editable(column) решает, можно ли править колонку; onEdit(row, column, raw) → { ok, error? } принимает значение
//    (разбирает и отправляет), а сохранение и откат при ошибке ведёт родитель;
//  · cellErrors и pending — ошибки и ожидание сохранения по ключу строка:колонка;
//  · Shift+щелчок и Shift+стрелки выделяют диапазон; Ctrl+C копирует его (формат Excel), Ctrl+V вставляет значения от
//    верхнего левого угла выделения (onPasteText), Delete очищает диапазон (onClearRange), Ctrl+D заполняет вниз
//    значением первой строки (onFillDown). Саму запись и подтверждение ведёт родитель (этап 10);
//  · onDeleteRow(row) — если передан, в конце каждой строки кнопка удаления (свои таблицы, этап 7.5);
//  · onEditingChange(true|false) — открылся или закрылся редактор: пока он открыт, родитель не подменяет строки;
//  · оформление (необязательно): layout — ширины колонок и закрепление первой колонки; onResizeColumn(key, width,
//    snapshot, final) и onResetWidth(key) — изменение ширины за край заголовка; totals и aggregate — итоговая строка;
//    fills — заливка ячеек { rowId: { колонка: цвет } }, canFill и onFill(cells, color) — панель цветов над таблицей;
//  · onUndo / onRedo — Ctrl+Z и Ctrl+Y (Ctrl+Shift+Z); саму историю ведёт родитель;
//  · rules — правила условного форматирования (conditional.js); цвет, поставленный вручную, сильнее правила;
//  · columnAggs и onSetColumnAggregate — функция итога для каждой числовой колонки (иначе общая `aggregate`);
//  · onSetSort(key, "asc"|"desc"|null, { add, remove }), onHideColumn(key), onToggleFreeze(), onMoveColumn(key, ±1), onFilterColumn(key) —
//    действия меню заголовка (правый щелчок или ▾); onReorderColumns(from, to) — перетаскивание заголовков;
//  · onSort(key, { multi }) — щелчок по заголовку; с Shift колонка добавляется к сортировке (до трёх колонок);
//  · onShowHistory(rowId, columnKey) — «История изменений ячейки» в меню ячейки (правый щелчок или Shift+F10);
//  · Ctrl+A выделяет всю страницу, Ctrl+C копирует выделение, Ctrl+Shift+C — вместе со строкой заголовков.
export function DataGrid({
    columns, items, sort, onSort, loading,
    editable = () => false, onEdit = () => ({ ok: true }), cellErrors = {}, pending = {}, users = [], usersById = {},
    onEditingChange, onDeleteRow, onDuplicateRow, onOpenRow, onShowLinks, onShowDiscussion, onPickRelation, onPasteText, onClearRange, onFillDown,
    layout = null, onResizeColumn, onResetWidth, totals = null, aggregate = "sum", fills = {}, canFill = false, onFill,
    onUndo, onRedo, rules = [], jump = null,
    columnAggs = {}, onSetColumnAggregate, onSetSort, onHideColumn, onToggleFreeze, onMoveColumn, onReorderColumns, onFilterColumn,
    onShowHistory,
}) {
    const [selected, setSelected] = useState(null);
    const [extent, setExtent] = useState(null); // противоположный угол выделенного диапазона; null — выделена одна ячейка
    const [editing, setEditing] = useState(null); // { r, c, initialText }
    const wrapRef = useRef(null);
    const rowCount = items.length;
    const colCount = columns.length;
    const sel = selected && selected.r < rowCount && selected.c < colCount ? selected : null;
    const end = extent && extent.r < rowCount && extent.c < colCount ? extent : null;
    const rect = sel ? selectionRect(sel, end) : null;
    const multi = rect !== null && rectCells(rect) > 1;
    const selectCell = next => { setSelected(next); setExtent(null); };
    // переход по номеру: `jump` — { index, n }; n меняется при каждом переходе
    useEffect(() => {
        if (!jump || jump.index >= items.length) return;
        selectCell({ r: jump.index, c: 0 });
        wrapRef.current?.focus({ preventScroll: true });
    }, [jump?.n, items]); // eslint-disable-line react-hooks/exhaustive-deps
    const [cellMenu, setCellMenu] = useState(null); // { rowId, key, x, y } — меню ячейки
    const openCellMenu = (r, ci, x, y) => {
        const row = items[r];
        if (row) setCellMenu({ rowId: row._id, key: columns[ci].key, x, y });
    };
    const [dragKey, setDragKey] = useState(null); // колонка, которую тащат за заголовок
    const [overKey, setOverKey] = useState(null); // колонка, над которой она сейчас
    const copyWithHeaders = useRef(false);
    const [menu, setMenu] = useState(null); // { key, x, y, trigger } — открытое меню заголовка
    const openMenu = (column, x, y, trigger) => setMenu({ key: column.key, x, y, trigger });
    const closeMenu = restoreFocus => {
        const trigger = menu?.trigger;
        setMenu(null);
        if (restoreFocus) trigger?.focus?.();
    };
    const menuColumn = menu ? columns.find(c => c.key === menu.key) : null;
    const menuItems = menuColumn ? buildMenuItems({
        column: menuColumn, sortDir: sortDirection(sort, menuColumn.key), sortCount: sort?.length ?? 0,
        canHide: columns.length > 1 && !!onHideColumn,
        canMoveLeft: !!onMoveColumn && columns[0]?.key !== menuColumn.key, canMoveRight: !!onMoveColumn && columns.at(-1)?.key !== menuColumn.key,
        canFilter: !!onFilterColumn && !!menuColumn.filterable, canSelect: rowCount > 0,
        isFirst: columns[0]?.key === menuColumn.key && !!onToggleFreeze, frozen: !!layout?.freeze,
        hasWidth: layout?.widths?.[menuColumn.key] !== undefined && !!onResetWidth,
        aggregate: onSetColumnAggregate && isSummable(menuColumn) ? aggregateFor(columnAggs, menuColumn.key, aggregate) : null,
    }) : [];
    const chooseMenuItem = id => {
        const key = menu.key;
        const fn = aggregateOfItem(id);
        setMenu(null);
        if (fn) onSetColumnAggregate?.(key, fn);
        else if (id === "sort-asc") onSetSort?.(key, "asc");
        else if (id === "sort-desc") onSetSort?.(key, "desc");
        else if (id === "sort-add-asc") onSetSort?.(key, "asc", { add: true });
        else if (id === "sort-add-desc") onSetSort?.(key, "desc", { add: true });
        else if (id === "sort-remove") onSetSort?.(key, null, { remove: true });
        else if (id === "sort-clear") onSetSort?.(key, null);
        else if (id === "filter") onFilterColumn?.(key);
        else if (id === "move-left") onMoveColumn?.(key, -1);
        else if (id === "move-right") onMoveColumn?.(key, 1);
        else if (id === "select-column") {
            const c = columns.findIndex(col => col.key === key);
            selectCell({ r: 0, c });
            setExtent({ r: rowCount - 1, c }); // вся колонка страницы; дальше Ctrl+C
            wrapRef.current?.focus();
            return;
        }
        else if (id === "hide") onHideColumn?.(key);
        else if (id === "freeze") onToggleFreeze?.();
        else if (id === "reset-width") onResetWidth?.(key);
        menu.trigger?.focus?.();
    };
    const styleRow = useMemo(() => rowStyler(rules, columns, todayNumber()), [rules, columns]);
    const sized = !!layout && Object.keys(layout.widths).length > 0;
    const frozen = !!layout?.freeze;
    const widthOf = c => layout?.widths[c.key] ?? DEFAULT_COL_WIDTH;
    const hasActions = Boolean(onDeleteRow || onOpenRow || onShowLinks || onShowDiscussion);
    const actionsWidth = (onDuplicateRow ? 88 : 48) + (onShowLinks ? 40 : 0) + (onShowDiscussion ? 40 : 0);
    const tableWidth = sized ? columns.reduce((sum, c) => sum + widthOf(c), hasActions ? actionsWidth : 0) : undefined;

    // Ширина колонки: тянем за правый край заголовка. Первое движение фиксирует ширину всех колонок (snapshot),
    // чтобы остальные не «прыгнули»; запоминается, когда кнопку отпустили.
    const startResize = (e, key, index) => {
        e.preventDefault();
        e.stopPropagation();
        const heads = wrapRef.current?.querySelectorAll("thead th") ?? [];
        const snapshot = {};
        columns.forEach((c, i) => { snapshot[c.key] = heads[i]?.getBoundingClientRect().width ?? DEFAULT_COL_WIDTH; });
        const startX = e.clientX;
        const startWidth = snapshot[columns[index].key];
        const move = ev => onResizeColumn?.(key, startWidth + (ev.clientX - startX), snapshot, false);
        const up = ev => {
            window.removeEventListener("mousemove", move);
            window.removeEventListener("mouseup", up);
            onResizeColumn?.(key, startWidth + (ev.clientX - startX), snapshot, true);
        };
        window.addEventListener("mousemove", move);
        window.addEventListener("mouseup", up);
    };
    const hasMenu = !!(onSetSort || onHideColumn || onSetColumnAggregate);
    const paint = color => { if (rect && onFill) onFill(fillCells({ columns, items, rect }), color); };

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
        if (column.type === "relation") { onPickRelation?.(items[r], column); return; } // записи выбирают в окне
        setEditing({ r, c, initialText });
    };

    const onKeyDown = e => {
        if (editing || e.target !== e.currentTarget) return; // клавиши редактора обрабатывает редактор
        // Отмена и повтор по физическим клавишам Z/Y, чтобы работали и в русской раскладке
        if ((e.ctrlKey || e.metaKey) && !e.altKey && (e.code === "KeyZ" || e.code === "KeyY")) {
            e.preventDefault();
            if (e.code === "KeyY" || e.shiftKey) onRedo?.();
            else onUndo?.();
            return;
        }
        if ((e.ctrlKey || e.metaKey) && !e.altKey && e.code === "KeyA" && rowCount && colCount) {
            e.preventDefault(); // выделить всю страницу; Ctrl+C скопирует её в Excel
            selectCell({ r: 0, c: 0 });
            setExtent({ r: rowCount - 1, c: colCount - 1 });
            return;
        }
        if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.code === "KeyC") copyWithHeaders.current = true; // само копирование сделает событие copy
        if (!sel) {
            if (rowCount && (NAV_KEYS.includes(e.key) || e.key === "Enter")) { e.preventDefault(); selectCell({ r: 0, c: 0 }); }
            return;
        }
        const column = columns[sel.c];
        if (e.shiftKey && ARROW_KEYS.includes(e.key)) {
            e.preventDefault();
            setExtent(moveSelection(end ?? sel, e.key, rowCount, colCount)); // Shift+стрелки растягивают диапазон
        } else if (NAV_KEYS.includes(e.key)) {
            e.preventDefault();
            selectCell(moveSelection(sel, e.key, rowCount, colCount));
        } else if (e.key === "Escape" && end) {
            setExtent(null);
        } else if ((e.ctrlKey || e.metaKey) && !e.altKey && e.code === "KeyD") {
            // по физической клавише (и в русской раскладке) и всегда с отменой: иначе браузер предложит закладку
            e.preventDefault();
            if (!onFillDown) return;
            if (rect.r1 > rect.r0) onFillDown(rect);
            else if (rect.r0 > 0) onFillDown({ ...rect, r0: rect.r0 - 1 }); // одна строка — взять значения сверху
        } else if ((e.key === "Delete" || e.key === "Backspace") && multi && onClearRange) {
            e.preventDefault();
            onClearRange(rect);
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
            const typed = ["text", "textarea", "number", "id"].includes(editorKind(column)) ? e.key : undefined;
            startEdit(sel.r, sel.c, typed);
        }
    };

    const commit = (raw, how) => {
        const { r, c } = editing;
        const result = onEdit(items[r], columns[c], raw);
        if (result.ok === false) return result; // редактор остаётся открытым и показывает причину
        setEditing(null);
        if (how !== "blur") selectCell(selectionAfterCommit({ r, c }, how, rowCount, colCount));
        wrapRef.current?.focus();
        return { ok: true };
    };
    const cancel = () => {
        setEditing(null);
        wrapRef.current?.focus();
    };

    // Буфер обмена. Браузер присылает copy/paste не на элемент в фокусе, а туда, где стоит курсор выделения (обычно
    // это ячейка, по которой щёлкнули, а бывает и вовсе вне таблицы), поэтому слушаем документ и смотрим на фокус.
    const onCopy = e => {
        if (editing || document.activeElement !== wrapRef.current || !rect) return;
        // выделенный мышью кусок текста внутри одной ячейки копируется как обычно
        if (!multi && String(window.getSelection?.() ?? "")) return;
        e.preventDefault();
        const matrix = rangeToMatrix({ columns, items, rect });
        const withHeaders = copyWithHeaders.current;
        copyWithHeaders.current = false;
        if (withHeaders) matrix.unshift(columns.slice(rect.c0, rect.c1 + 1).map(c => c.label));
        e.clipboardData.setData("text/plain", toClipboardText(matrix));
    };
    const onPaste = e => {
        if (editing || document.activeElement !== wrapRef.current || !rect || !onPasteText) return;
        e.preventDefault();
        const text = e.clipboardData.getData("text/plain");
        if (text) onPasteText(rect, text);
    };
    const clipboardRef = useRef(null);
    clipboardRef.current = { onCopy, onPaste }; // всегда свежее выделение без переподписки
    useEffect(() => {
        const copy = e => clipboardRef.current.onCopy(e);
        const paste = e => clipboardRef.current.onPaste(e);
        document.addEventListener("copy", copy);
        document.addEventListener("paste", paste);
        return () => {
            document.removeEventListener("copy", copy);
            document.removeEventListener("paste", paste);
        };
    }, []);

    return (
        <>
        {canFill && onFill && (
            <div className="tbl-fillbar" role="group" aria-label="Заливка выделенных ячеек">
                <span className="tbl-fillbar-label">Заливка{rect ? ` (${rectCells(rect)})` : ""}:</span>
                {FILL_PALETTE.map(p => (
                    <button
                        key={p.key} type="button" className={`tbl-swatch ${fillClass(p.key)}`} disabled={!rect}
                        title={p.label} aria-label={`Залить: ${p.label}`} onClick={() => paint(p.key)}
                    />
                ))}
                <button type="button" className="btn btn-ghost btn-sm" disabled={!rect} onClick={() => paint(null)}>Снять заливку</button>
                {!rect && <span className="tbl-fillbar-hint">выберите ячейку или диапазон (Shift+щелчок)</span>}
            </div>
        )}
        <div
            ref={wrapRef} className={`tbl-wrap${loading ? " is-loading" : ""}`} aria-busy={loading}
            tabIndex={0} onKeyDown={onKeyDown} aria-label="Таблица: стрелки перемещают, Enter правит"
            onContextMenu={onShowHistory ? e => {
                // Клавиша меню / Shift+F10 даёт событие на самой таблице: открываем меню у выделенной ячейки
                if (e.defaultPrevented || e.target !== e.currentTarget || !sel) return;
                e.preventDefault();
                const td = wrapRef.current?.querySelector(`[data-cell="${sel.r}:${sel.c}"]`);
                const box = td?.getBoundingClientRect();
                openCellMenu(sel.r, sel.c, box?.left ?? 0, box?.bottom ?? 0);
            } : undefined}
        >
            <table className={`tbl-grid${sized ? " is-sized" : ""}${frozen ? " has-frozen" : ""}`} role="grid" style={sized ? { width: tableWidth } : undefined}>
                {sized && (
                    <colgroup>
                        {columns.map(c => <col key={c.key} style={{ width: widthOf(c) }} />)}
                        {hasActions && <col style={{ width: actionsWidth }} />}
                    </colgroup>
                )}
                <thead>
                    <tr>
                        {columns.map((c, index) => {
                            const dir = sortDirection(sort, c.key);
                            const headClasses = [c.type === "number" ? "tbl-num" : "", frozen && index === 0 ? "tbl-frozen" : "", hasMenu ? "has-colmenu" : ""].filter(Boolean).join(" ");
                            return (
                                <th
                                    key={c.key} scope="col"
                                    className={[headClasses, dragKey === c.key ? "is-dragging" : "", dragKey && overKey === c.key && dragKey !== c.key ? "is-drop-target" : ""].filter(Boolean).join(" ") || undefined}
                                    draggable={!!onReorderColumns}
                                    onDragStart={onReorderColumns ? e => { e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", c.key); setDragKey(c.key); } : undefined}
                                    onDragOver={onReorderColumns && dragKey ? e => { if (dragKey === c.key) return; e.preventDefault(); e.dataTransfer.dropEffect = "move"; setOverKey(c.key); } : undefined}
                                    onDragLeave={onReorderColumns ? () => setOverKey(k => (k === c.key ? null : k)) : undefined}
                                    onDrop={onReorderColumns ? e => { e.preventDefault(); if (dragKey && dragKey !== c.key) onReorderColumns(dragKey, c.key); setDragKey(null); setOverKey(null); } : undefined}
                                    onDragEnd={onReorderColumns ? () => { setDragKey(null); setOverKey(null); } : undefined}
                                    aria-sort={dir === "asc" ? "ascending" : dir === "desc" ? "descending" : "none"}
                                    onContextMenu={hasMenu ? e => {
                                        e.preventDefault();
                                        // Клавиша меню даёт событие без координат: тогда открываем у кнопки заголовка
                                        const rect = e.currentTarget.getBoundingClientRect();
                                        const fromKeyboard = e.clientX === 0 && e.clientY === 0;
                                        openMenu(c, fromKeyboard ? rect.left : e.clientX, fromKeyboard ? rect.bottom : e.clientY, e.currentTarget.querySelector(".tbl-th-btn"));
                                    } : undefined}
                                >
                                    <button
                                        type="button" className="tbl-th-btn" disabled={!c.sortable} onClick={e => onSort(c.key, { multi: e.shiftKey })}
                                        title={c.sortable ? "Щелчок — сортировка; Shift+щелчок — добавить к сортировке" : undefined}
                                        title={c.sortable ? "Сортировать" : "По этой колонке сортировать нельзя"}
                                    >
                                        <span title={c.description ?? undefined}>{c.label}</span>
                                        {c.required && <span className="tbl-ro-mark" role="img" aria-label="Обязательная" title="Обязательная колонка">*</span>}
                                        {c.description && <span className="tbl-ro-mark" role="img" aria-label={c.description} title={c.description}>ⓘ</span>}
                                        {c.formula != null && <span className="tbl-ro-mark" role="img" aria-label="Формула" title={`Формула: ${c.formula}`}>ƒ</span>}
                                        {c.linked && <span className="tbl-ro-mark" title="Из связанной записи или расчётная: только чтение">🔒</span>}
                                        {dir && <span className="tbl-sort-mark" aria-hidden="true">{(sort?.length ?? 0) > 1 ? sortPosition(sort, c.key) : ""}{dir === "asc" ? "▲" : "▼"}</span>}
                                    </button>
                                    {hasMenu && (
                                        <button
                                            type="button" className="tbl-colmenu-btn" aria-haspopup="menu" aria-expanded={menu?.key === c.key}
                                            aria-label={`Меню колонки «${c.label}»`} title="Меню колонки"
                                            onClick={e => {
                                                e.stopPropagation();
                                                const rect = e.currentTarget.getBoundingClientRect();
                                                if (menu?.key === c.key) setMenu(null);
                                                else openMenu(c, rect.left, rect.bottom + 2, e.currentTarget);
                                            }}
                                        >▾</button>
                                    )}
                                    {onResizeColumn && (
                                        <span
                                            className="tbl-resize" role="separator" aria-orientation="vertical"
                                            title="Потяните, чтобы изменить ширину; двойной щелчок — сбросить"
                                            onMouseDown={e => startResize(e, c.key, index)}
                                            onClick={e => e.stopPropagation()}
                                            onDoubleClick={() => onResetWidth?.(c.key)}
                                        />
                                    )}
                                </th>
                            );
                        })}
                        {hasActions && <th scope="col" className="tbl-act-col"><span className="tbl-sr">Действия</span></th>}
                    </tr>
                </thead>
                <tbody>
                    {items.map((row, r) => {
                        const styleOf = styleRow(row);
                        return (
                        <tr key={row._id}>
                            {columns.map((c, ci) => {
                                const value = row[c.key];
                                const text = c.type === "relation"
                                    ? (row[`${c.key}_name`] ?? (value ?? []).map(id => `№ ${id}`).join(", "))
                                    : c.type === "user" && value != null ? (usersById[value] ?? `#${value}`) : formatCell(value, c);
                                const key = cellKey(row._id, c.key);
                                const isSelected = sel?.r === r && sel?.c === ci;
                                const isEditing = editing?.r === r && editing?.c === ci;
                                const look = styleOf(c);
                                const classes = [
                                    c.type === "number" ? "tbl-num" : "", c.linked ? "tbl-linked" : "", editable(c) ? "tbl-editable" : "",
                                    isSelected ? "tbl-selected" : "", multi && inRect(rect, r, ci) ? "tbl-range" : "",
                                    isEditing ? "tbl-editing" : "",
                                    cellErrors[key] ? "tbl-cell-error" : "", pending[key] ? "tbl-pending" : "",
                                    fillClass(fills?.[String(row._id)]?.[c.key] ?? look.color), look.textColor ? `tbl-text-${look.textColor}` : "", look.bold ? "tbl-bold" : "", frozen && ci === 0 ? "tbl-frozen" : "",
                                ].filter(Boolean).join(" ");
                                return (
                                    <td
                                        key={c.key} className={classes || undefined} data-cell={`${r}:${ci}`}
                                        aria-selected={isSelected || undefined} title={cellErrors[key] || text || undefined}
                                        onMouseDown={e => { if (e.shiftKey) e.preventDefault(); }} // Shift+щелчок не выделяет текст
                                        onClick={e => {
                                            if (e.shiftKey && sel) setExtent({ r, c: ci }); // Shift+щелчок растягивает диапазон
                                            else selectCell({ r, c: ci });
                                            if (!isEditing) wrapRef.current?.focus();
                                        }}
                                        onDoubleClick={() => startEdit(r, ci)}
                                        onContextMenu={onShowHistory ? e => {
                                            e.preventDefault();
                                            if (!(multi && inRect(rect, r, ci))) selectCell({ r, c: ci }); // внутри выделенного диапазона выделение не сбрасываем
                                            wrapRef.current?.focus();
                                            openCellMenu(r, ci, e.clientX, e.clientY);
                                        } : undefined}
                                    >
                                        {isEditing ? (
                                            <CellEditor
                                                column={c} value={value} users={users} initialText={editing.initialText}
                                                onCommit={commit} onCancel={cancel}
                                            />
                                        ) : linkHref(value, c.format) ? (
                                            // щелчок по ссылке открывает её; правка ячейки — двойным щелчком рядом или Enter
                                            <a href={linkHref(value, c.format)} target="_blank" rel="noopener noreferrer" onClick={e => e.stopPropagation()} onDoubleClick={e => e.stopPropagation()}>{text}</a>
                                        ) : (text || <span className="tbl-empty">—</span>)}
                                    </td>
                                );
                            })}
                            {hasActions && (
                                <td className="tbl-act-col">
                                    {onOpenRow && <button type="button" className="btn btn-ghost btn-sm" aria-label={`Открыть задачу ${row._id}`} title="Открыть в списке задач" onClick={() => onOpenRow(row)}>↗</button>}
                                    {onShowDiscussion && <button type="button" className="btn btn-ghost btn-sm" aria-label={`Комментарии и файлы строки ${row._id}`} title="Комментарии и файлы" onClick={() => onShowDiscussion(row)}>💬</button>}
                                    {onShowLinks && <button type="button" className="btn btn-ghost btn-sm" aria-label={`Связи строки ${row._id}`} title="Связи строки" onClick={() => onShowLinks(row)}>⇄</button>}
                                    {onDuplicateRow && <button type="button" className="btn btn-ghost btn-sm" aria-label={`Дублировать строку ${row._id}`} title="Дублировать строку" onClick={() => onDuplicateRow(row)}>⧉</button>}
                                    {onDeleteRow && <button type="button" className="btn btn-ghost btn-sm" aria-label={`Удалить строку ${row._id}`} title="Удалить строку" onClick={() => onDeleteRow(row)}>🗑</button>}
                                </td>
                            )}
                        </tr>
                    );
                        })}
                </tbody>
                {totals && (
                    <tfoot>
                        <tr className="tbl-totals-row" title={`Итоги по всем строкам под условиями (${totals.rows ?? 0})`}>
                            {columns.map((c, ci) => {
                                const fn = aggregateFor(columnAggs, c.key, aggregate);
                                const text = totalCellText(c, totals, fn);
                                const label = ci === 0 && !text && !isSummable(c) ? "Итого" : "";
                                const classes = [c.type === "number" ? "tbl-num" : "", frozen && ci === 0 ? "tbl-frozen" : ""].filter(Boolean).join(" ");
                                return (
                                    <td key={c.key} className={classes || undefined}>
                                        {text || label}
                                        {onSetColumnAggregate && isSummable(c) && (
                                            <select
                                                className="tbl-total-fn" value={fn} aria-label={`Итог колонки «${c.label}»`} title="Функция итога"
                                                onChange={e => onSetColumnAggregate(c.key, e.target.value)}
                                            >
                                                {AGGREGATES.map(a => <option key={a.key} value={a.key}>{a.label}</option>)}
                                            </select>
                                        )}
                                    </td>
                                );
                            })}
                            {hasActions && <td className="tbl-act-col" />}
                        </tr>
                    </tfoot>
                )}
            </table>
        </div>
        {cellMenu && (
            <ColumnMenu
                items={[{ id: "history", kind: "action", label: "История изменений ячейки…" }]} x={cellMenu.x} y={cellMenu.y} label="Меню ячейки"
                onSelect={() => { const { rowId, key } = cellMenu; setCellMenu(null); onShowHistory?.(rowId, key); }}
                onClose={restoreFocus => { setCellMenu(null); if (restoreFocus) wrapRef.current?.focus(); }}
            />
        )}
        {menu && menuColumn && (
            <ColumnMenu items={menuItems} x={menu.x} y={menu.y} label={`Меню колонки «${menuColumn.label}»`} onSelect={chooseMenuItem} onClose={closeMenu} />
        )}
        </>
    );
}
