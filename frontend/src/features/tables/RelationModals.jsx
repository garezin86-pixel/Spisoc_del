import { useEffect, useState } from "react";
import { Modal } from "../../components/Modal";
import { getRelationOptions, getRowLinks } from "./tablesApi";

/** Следующий набор выбранных записей: у одиночной связи щелчок заменяет выбор. */
export function toggleRecord(chosen, record, multiple) {
    if (chosen.some(r => r.id === record.id)) return chosen.filter(r => r.id !== record.id);
    return multiple ? [...chosen, record] : [record];
}

// Выбор записей для ячейки-связи: поиск по названию или номеру, выбранное видно отдельно.
export function RelationPicker({ token, tableId, column, ids, names, multiple, onSave, onClose }) {
    const [search, setSearch] = useState("");
    const [options, setOptions] = useState(null);
    const [error, setError] = useState(null);
    // названия уже выбранных известны только все вместе; по одному показываем номер, пока запись не найдётся
    const [chosen, setChosen] = useState(() => (ids ?? []).map(id => ({ id, label: ids.length === 1 && names ? names : `№ ${id}` })));
    const columnId = column.key.slice(1);

    useEffect(() => {
        let cancelled = false;
        const timer = setTimeout(() => {
            getRelationOptions(token, tableId, columnId, search.trim())
                .then(list => {
                    if (cancelled) return;
                    setOptions(list);
                    setChosen(current => current.map(c => list.find(o => o.id === c.id) ?? c));
                })
                .catch(e => { if (!cancelled) setError(e.message); });
        }, search ? 250 : 0);
        return () => { cancelled = true; clearTimeout(timer); };
    }, [token, tableId, columnId, search]);

    const save = () => {
        const result = onSave(chosen.map(r => r.id));
        if (result?.ok === false) setError(result.error);
        else onClose();
    };

    return (
        <Modal title={`${column.label}: выбор записей`} onClose={onClose} width={480}>
            {error && <div className="alert" role="alert">{error}</div>}
            <input className="form-input" type="search" placeholder="Поиск по названию или номеру" aria-label="Поиск записей" value={search} onChange={e => setSearch(e.target.value)} />
            <div className="tbl-chips">
                {chosen.map(r => (
                    <span key={r.id} className="meta-chip tbl-chip">
                        {r.label}
                        <button type="button" className="tbl-chip-x" aria-label={`Убрать ${r.label}`} onClick={() => setChosen(c => c.filter(x => x.id !== r.id))}>✕</button>
                    </span>
                ))}
                {!chosen.length && <span className="tbl-hint">Ничего не выбрано</span>}
            </div>
            <ul className="tbl-record-list">
                {!options && !error && <li className="tbl-hint">Загрузка…</li>}
                {options?.length === 0 && <li className="tbl-hint">Записей не найдено.</li>}
                {(options ?? []).map(o => (
                    <li key={o.id}>
                        <label>
                            <input type={multiple ? "checkbox" : "radio"} checked={chosen.some(r => r.id === o.id)} onChange={() => setChosen(c => toggleRecord(c, o, multiple))} />
                            {" "}{o.label} <span className="tbl-hint">№ {o.id}</span>
                        </label>
                    </li>
                ))}
            </ul>
            <div className="tbl-modal-actions">
                <button type="button" className="btn btn-primary btn-sm" onClick={save}>Сохранить</button>
            </div>
        </Modal>
    );
}

function LinkList({ title, groups, onOpen, onClose }) {
    if (!groups.length) return null;
    return (
        <>
            <div className="form-label">{title}</div>
            {groups.map(g => (
                <div key={`${g.table_id}:${g.column_name}`}>
                    <div className="tbl-hint">{g.table_name} · {g.column_name}</div>
                    <ul className="tbl-rules">
                        {g.items.map(item => (
                            <li key={item.id} className="tbl-rule">
                                <span className="tbl-rule-text">{item.label}</span>
                                {onOpen && <button type="button" className="btn btn-ghost btn-sm" onClick={() => { onClose(); onOpen(g.table_id, item.id); }}>Открыть</button>}
                            </li>
                        ))}
                    </ul>
                </div>
            ))}
        </>
    );
}

// Связи строки: куда ссылается она и кто ссылается на неё.
export function LinksModal({ token, tableId, rowId, onOpen, onClose }) {
    const [links, setLinks] = useState(null);
    const [error, setError] = useState(null);
    useEffect(() => {
        let cancelled = false;
        getRowLinks(token, tableId, rowId)
            .then(r => { if (!cancelled) setLinks(r); })
            .catch(e => { if (!cancelled) setError(e.message); });
        return () => { cancelled = true; };
    }, [token, tableId, rowId]);
    return (
        <Modal title={`Связи строки № ${rowId}`} onClose={onClose} width={520}>
            {error && <div className="alert" role="alert">{error}</div>}
            {!links && !error && <div className="tbl-hint">Загрузка…</div>}
            {links && !links.outgoing.length && !links.incoming.length && <div className="tbl-hint">Связей нет.</div>}
            {links && (
                <>
                    <LinkList title="Ссылается на" groups={links.outgoing} onOpen={onOpen} onClose={onClose} />
                    <LinkList title="На неё ссылаются" groups={links.incoming} onOpen={onOpen} onClose={onClose} />
                </>
            )}
        </Modal>
    );
}
