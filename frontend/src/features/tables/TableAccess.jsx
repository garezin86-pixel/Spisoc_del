import { useEffect, useState } from "react";
import { getTableGroups, listCompanyGroups, setTableGroups } from "./tablesApi";

export const ROLES = { viewer: "читатель", editor: "редактор", admin: "администратор" };
export const roleOf = entry => (entry.is_admin ? "admin" : entry.can_edit ? "editor" : "viewer");
export const withRole = (entry, role) => ({ ...entry, can_edit: role !== "viewer", is_admin: role === "admin" });

export function RoleSelect({ entry, label, disabled, onChange }) {
    return (
        <select className="form-input tbl-group-op" aria-label={label} value={roleOf(entry)} disabled={disabled} onChange={e => onChange(withRole(entry, e.target.value))}>
            {Object.entries(ROLES).map(([value, text]) => <option key={value} value={value}>{text}</option>)}
        </select>
    );
}

// Доступ группам: все участники группы получают выбранную роль.
export function TableGroups({ token, tableId, disabled }) {
    const [grants, setGrants] = useState(null);
    const [groups, setGroups] = useState([]);
    const [pick, setPick] = useState("");
    const [error, setError] = useState(null);
    const [busy, setBusy] = useState(false);
    const [dirty, setDirty] = useState(false);

    useEffect(() => {
        let cancelled = false;
        getTableGroups(token, tableId).then(list => { if (!cancelled) setGrants(list); }).catch(e => { if (!cancelled) setError(e.message); });
        listCompanyGroups(token)
            .then(r => { if (!cancelled) setGroups(Array.isArray(r) ? r : r?.items ?? r?.data ?? []); })
            .catch(e => { if (!cancelled) setError(e.message); });
        return () => { cancelled = true; };
    }, [token, tableId]);

    const change = next => { setGrants(next); setDirty(true); };
    const free = groups.filter(g => !(grants ?? []).some(x => x.group_id === g.id));
    const save = async () => {
        setBusy(true);
        setError(null);
        try {
            setGrants(await setTableGroups(token, tableId, grants.map(({ group_id, can_edit, is_admin }) => ({ group_id, can_edit, is_admin }))));
            setDirty(false);
        } catch (e) {
            setError(e.message);
        } finally {
            setBusy(false);
        }
    };

    return (
        <div>
            <div className="form-label" style={{ marginTop: 14 }}>Доступ групп</div>
            {error && <div className="alert" role="alert">{error}</div>}
            <ul className="tbl-members">
                {(grants ?? []).map(g => (
                    <li key={g.group_id}>
                        <span className="tbl-members-name">{g.name}</span>
                        <RoleSelect entry={g} label={`Роль группы ${g.name}`} disabled={disabled || busy} onChange={next => change(grants.map(x => (x.group_id === g.group_id ? next : x)))} />
                        <button type="button" className="btn btn-ghost btn-sm" aria-label={`Убрать группу ${g.name}`} disabled={disabled || busy} onClick={() => change(grants.filter(x => x.group_id !== g.group_id))}>✕</button>
                    </li>
                ))}
            </ul>
            <div className="tbl-members-add">
                <select className="form-input" aria-label="Добавить группу" value={pick} disabled={disabled || busy} onChange={e => setPick(e.target.value)}>
                    <option value="">— выберите группу —</option>
                    {free.map(g => <option key={g.id} value={g.id}>{g.name}</option>)}
                </select>
                <button
                    type="button" className="btn btn-ghost btn-sm" disabled={disabled || busy || !pick || !grants}
                    onClick={() => { const g = groups.find(x => String(x.id) === pick); change([...grants, { group_id: g.id, name: g.name, can_edit: true, is_admin: false }]); setPick(""); }}
                >Добавить</button>
                <button type="button" className="btn btn-primary btn-sm" disabled={disabled || busy || !dirty} onClick={save}>Сохранить группы</button>
            </div>
        </div>
    );
}
