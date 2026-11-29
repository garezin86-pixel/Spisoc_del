import { useEffect, useRef, useState } from "react";

// Меню «Колонки»: что показывать и в каком порядке. Видимые колонки идут первыми (со стрелками порядка), скрытые — ниже.
export function ColumnPicker({ allColumns, keys, onToggle, onMove, onReset }) {
    const [open, setOpen] = useState(false);
    const rootRef = useRef(null);

    useEffect(() => {
        if (!open) return undefined;
        const onDown = e => { if (rootRef.current && !rootRef.current.contains(e.target)) setOpen(false); };
        const onKey = e => { if (e.key === "Escape") setOpen(false); };
        document.addEventListener("mousedown", onDown);
        document.addEventListener("keydown", onKey);
        return () => {
            document.removeEventListener("mousedown", onDown);
            document.removeEventListener("keydown", onKey);
        };
    }, [open]);

    const byKey = new Map(allColumns.map(c => [c.key, c]));
    const visible = keys.map(k => byKey.get(k)).filter(Boolean);
    const hidden = allColumns.filter(c => !keys.includes(c.key));

    return (
        <div className="tbl-picker" ref={rootRef}>
            <button type="button" className="btn btn-ghost btn-sm" aria-expanded={open} onClick={() => setOpen(o => !o)}>
                Колонки · {visible.length}
            </button>
            {open && (
                <div className="tbl-popover" role="dialog" aria-label="Выбор колонок">
                    <ul className="tbl-picker-list">
                        {visible.map((c, i) => (
                            <li key={c.key}>
                                <label className="tbl-picker-item">
                                    <input type="checkbox" checked disabled={visible.length === 1} onChange={() => onToggle(c.key)} />
                                    <span>{c.label}</span>
                                </label>
                                <span className="tbl-picker-move">
                                    <button type="button" className="btn btn-ghost btn-sm" aria-label={`${c.label}: левее`} disabled={i === 0} onClick={() => onMove(c.key, -1)}>↑</button>
                                    <button type="button" className="btn btn-ghost btn-sm" aria-label={`${c.label}: правее`} disabled={i === visible.length - 1} onClick={() => onMove(c.key, 1)}>↓</button>
                                </span>
                            </li>
                        ))}
                        {hidden.length > 0 && <li className="tbl-picker-sep">Скрыты</li>}
                        {hidden.map(c => (
                            <li key={c.key}>
                                <label className="tbl-picker-item is-hidden">
                                    <input type="checkbox" checked={false} onChange={() => onToggle(c.key)} />
                                    <span>{c.label}</span>
                                </label>
                            </li>
                        ))}
                    </ul>
                    <button type="button" className="btn btn-ghost btn-sm" onClick={onReset}>По умолчанию</button>
                </div>
            )}
        </div>
    );
}
