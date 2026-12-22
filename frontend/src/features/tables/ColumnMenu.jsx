import { useEffect, useLayoutEffect, useRef, useState } from "react";

// Меню заголовка колонки. Открывается правым щелчком, кнопкой ▾ или клавишей меню; закрывается по Esc, щелчку снаружи,
// прокрутке и изменению размера окна. Стрелки, Home и End двигают по пунктам, Enter и пробел выбирают.
// Состав пунктов — в columnMenuItems.js; здесь только показ и клавиатура.
export function ColumnMenu({ items, x, y, label, onSelect, onClose }) {
    const ref = useRef(null);
    const [pos, setPos] = useState({ left: x, top: y });

    // Не даём меню уехать за край окна
    useLayoutEffect(() => {
        const rect = ref.current?.getBoundingClientRect();
        if (!rect) return;
        setPos({
            left: Math.max(4, Math.min(x, window.innerWidth - rect.width - 4)),
            top: Math.max(4, Math.min(y, window.innerHeight - rect.height - 4)),
        });
    }, [x, y, items.length]);

    const focusable = () => [...(ref.current?.querySelectorAll("[role^='menuitem']:not([disabled])") ?? [])];

    useEffect(() => {
        focusable()[0]?.focus();
        const outside = e => { if (!ref.current?.contains(e.target)) onClose(false); };
        const away = () => onClose(false);
        window.addEventListener("mousedown", outside);
        window.addEventListener("scroll", away, true);
        window.addEventListener("resize", away);
        window.addEventListener("blur", away);
        return () => {
            window.removeEventListener("mousedown", outside);
            window.removeEventListener("scroll", away, true);
            window.removeEventListener("resize", away);
            window.removeEventListener("blur", away);
        };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    const onKeyDown = e => {
        const buttons = focusable();
        const index = buttons.indexOf(document.activeElement);
        const go = next => { e.preventDefault(); buttons[(next + buttons.length) % buttons.length]?.focus(); };
        if (e.key === "ArrowDown") go(index + 1);
        else if (e.key === "ArrowUp") go(index < 0 ? buttons.length - 1 : index - 1);
        else if (e.key === "Home") go(0);
        else if (e.key === "End") go(buttons.length - 1);
        else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); onClose(true); }
        else if (e.key === "Tab") onClose(false);
    };

    return (
        <div ref={ref} role="menu" aria-label={label} className="tbl-colmenu" style={{ left: pos.left, top: pos.top }} onKeyDown={onKeyDown}>
            {items.map((item, i) => {
                if (item.kind === "separator") return <div key={`s${i}`} role="separator" className="tbl-colmenu-sep" />;
                if (item.kind === "heading") return <div key={`h${i}`} className="tbl-colmenu-head">{item.label}</div>;
                const radio = item.kind === "radio";
                return (
                    <button
                        key={item.id} type="button" role={radio ? "menuitemradio" : "menuitem"} aria-checked={radio ? !!item.checked : undefined}
                        className={`tbl-colmenu-item${item.checked ? " is-checked" : ""}`} disabled={item.disabled} onClick={() => onSelect(item.id)}
                    >
                        <span className="tbl-colmenu-tick" aria-hidden="true">{item.checked ? "✓" : ""}</span>
                        {item.label}
                    </button>
                );
            })}
        </div>
    );
}
