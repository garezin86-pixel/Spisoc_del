import { useCallback, useEffect, useRef, useState } from "react";
import { formatMoney } from "../../constants/crm";
import { itemPatch, itemsAccess, itemsTotal, MAX_ITEMS, MAX_NAME, newItemPayload, priceDraft } from "./equipment";
import { useRun } from "./modalKit";
import { addDealItem, deleteDealItem, listDealItems, suggestItemNames, updateDealItem } from "./tablesApi";

const SUGGEST_DELAY_MS = 250;

// Оборудование сделки в её карточке: список позиций, добавление с подсказкой названий, правка и удаление.
// Цена вводится вручную, валюта — валюты сделки; сумма позиций сумму сделки не меняет.
// Права: ответственный, admin, manager; после закрытия сделки — только admin и manager (сервер проверяет сам).
export function DealItemsPanel({ token, deal, canManage = false, currentUserId = null }) {
    const [items, setItems] = useState(null);
    const [loadError, setLoadError] = useState(null);
    const [name, setName] = useState("");
    const [priceText, setPriceText] = useState("");
    const [suggestions, setSuggestions] = useState([]);
    const [editing, setEditing] = useState(null); // { id, name, priceText }
    const { busy, error, setError, run } = useRun();
    const suggestSeq = useRef(0);

    const access = itemsAccess({ deal, canManage, currentUserId });
    const currency = deal.currency;

    const reload = useCallback(async () => {
        const list = await listDealItems(token, deal.id);
        setItems(list);
        return list;
    }, [token, deal.id]);

    useEffect(() => {
        let cancelled = false;
        listDealItems(token, deal.id)
            .then(list => { if (!cancelled) setItems(list); })
            .catch(e => { if (!cancelled) setLoadError(e.message); });
        return () => { cancelled = true; };
    }, [token, deal.id]);

    // Подсказка названий: запрос после паузы в наборе; устаревший ответ отбрасывается
    useEffect(() => {
        if (!access.allowed) return undefined;
        const id = ++suggestSeq.current;
        const timer = setTimeout(() => {
            suggestItemNames(token, name.trim())
                .then(list => { if (suggestSeq.current === id) setSuggestions(list ?? []); })
                .catch(() => { if (suggestSeq.current === id) setSuggestions([]); });
        }, SUGGEST_DELAY_MS);
        return () => clearTimeout(timer);
    }, [token, name, access.allowed]);

    const add = async e => {
        e.preventDefault();
        const payload = newItemPayload({ name, priceText });
        if (!payload.ok) { setError(payload.error); return; }
        const done = await run(async () => { await addDealItem(token, deal.id, payload.value); await reload(); return true; });
        if (done) { setName(""); setPriceText(""); }
    };

    const saveEdit = async () => {
        const item = items.find(i => i.id === editing.id);
        const result = itemPatch(item, editing);
        if (!result.ok) { setError(result.error); return; }
        if (Object.keys(result.value).length === 0) { setEditing(null); return; }
        const done = await run(async () => { await updateDealItem(token, deal.id, item.id, result.value); await reload(); return true; });
        if (done) setEditing(null);
    };

    const remove = async item => {
        if (!window.confirm(`Удалить «${item.name}» из сделки?`)) return;
        await run(async () => { await deleteDealItem(token, deal.id, item.id); await reload(); return true; });
    };

    const startEdit = item => { setError(null); setEditing({ id: item.id, name: item.name, priceText: priceDraft(item.price) }); };
    const total = items ? itemsTotal(items) : null;
    const listId = `deal-items-suggest-${deal.id}`;

    return (
        <div className="deal-items">
            <div className="section-title deal-items-title">Оборудование{items ? ` (${items.length})` : ""}</div>
            {loadError && <div className="alert" role="alert">{loadError}</div>}
            {!items && !loadError && <div className="tbl-hint">Загрузка…</div>}
            {error && <div className="alert" role="alert" style={{ marginBottom: 8 }}>{error}</div>}

            {items && items.length === 0 && <div className="tbl-hint">Оборудование не указано.</div>}
            {items && items.length > 0 && (
                <ul className="deal-items-list">
                    {items.map(item => (
                        <li key={item.id}>
                            {editing?.id === item.id ? (
                                <div className="deal-items-edit">
                                    <input
                                        className="form-input" aria-label="Название" value={editing.name} maxLength={MAX_NAME} autoFocus
                                        onChange={e => setEditing(s => ({ ...s, name: e.target.value }))}
                                        onKeyDown={e => { if (e.key === "Enter") { e.preventDefault(); saveEdit(); } else if (e.key === "Escape") { e.stopPropagation(); setEditing(null); } }}
                                    />
                                    <input
                                        className="form-input" aria-label="Цена" inputMode="decimal" placeholder="Цена" value={editing.priceText}
                                        onChange={e => setEditing(s => ({ ...s, priceText: e.target.value }))}
                                        onKeyDown={e => { if (e.key === "Enter") { e.preventDefault(); saveEdit(); } else if (e.key === "Escape") { e.stopPropagation(); setEditing(null); } }}
                                    />
                                    <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={saveEdit}>Сохранить</button>
                                    <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={() => setEditing(null)}>Отмена</button>
                                </div>
                            ) : (
                                <div className="deal-items-row">
                                    <span className="deal-items-name">{item.name}</span>
                                    <span className="deal-items-price">{item.price == null ? <span className="tbl-empty">без цены</span> : formatMoney(item.price, item.currency ?? currency)}</span>
                                    {access.allowed && (
                                        <span className="deal-items-actions">
                                            <button type="button" className="btn btn-ghost btn-sm" aria-label={`Изменить: ${item.name}`} disabled={busy} onClick={() => startEdit(item)}>✎</button>
                                            <button type="button" className="btn btn-ghost btn-sm" aria-label={`Удалить: ${item.name}`} disabled={busy} onClick={() => remove(item)}>🗑</button>
                                        </span>
                                    )}
                                </div>
                            )}
                        </li>
                    ))}
                </ul>
            )}
            {total && total.priced > 0 && (
                <div className="tbl-hint">Сумма цен позиций: <b>{formatMoney(total.amount, currency)}</b> (сумму сделки не меняет)</div>
            )}

            {access.allowed ? (
                items && items.length >= MAX_ITEMS ? (
                    <div className="tbl-hint">В сделке не больше {MAX_ITEMS} позиций.</div>
                ) : (
                    <form className="deal-items-add" onSubmit={add} noValidate>
                        <input
                            className="form-input" aria-label="Название оборудования" placeholder="Название оборудования" list={listId}
                            value={name} maxLength={MAX_NAME} disabled={busy || !items} onChange={e => setName(e.target.value)}
                        />
                        <datalist id={listId}>{suggestions.map(s => <option key={s} value={s} />)}</datalist>
                        <input
                            className="form-input" aria-label="Цена, необязательно" placeholder={`Цена, ${currency}`} inputMode="decimal"
                            value={priceText} disabled={busy || !items} onChange={e => setPriceText(e.target.value)}
                        />
                        <button type="submit" className="btn btn-primary btn-sm" disabled={busy || !items}>Добавить</button>
                    </form>
                )
            ) : (
                items && <div className="tbl-hint">{access.reason}</div>
            )}
        </div>
    );
}
