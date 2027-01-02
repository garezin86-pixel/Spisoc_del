import React, { useState, useEffect, useCallback, useRef } from "react";
import { apiRequest } from "../api";
import { GroupPanel } from "../components/GroupPanel";
import { Icon } from "../components/Icon";
import { ICONS } from "../constants/icons";
import { extractItems } from "../utils/extractItems";

export function GroupsTab({ token, currentRole, onGroupsChanged }) {
    const canManage = currentRole === "admin" || currentRole === "manager";
    // Создавать группы может только admin (POST /groups требует эту роль), управлять участниками — admin и manager.
    const canCreate = currentRole === "admin";
    const [groups, setGroups] = useState([]);
    const [allUsers, setAllUsers] = useState([]);
    const [loading, setLoading] = useState(false);
    const [showCreate, setShowCreate] = useState(false);
    const [newName, setNewName] = useState("");
    const [creating, setCreating] = useState(false);
    const [createError, setCreateError] = useState(null);

    const tokenRef = React.useRef(token);
    tokenRef.current = token;
    // loadingRef предотвращает двойной вызов при StrictMode double-mount
    const loadingRef = React.useRef(false);

    const loadGroups = useCallback(async () => {
        setLoading(true);
        try {
            const data = await apiRequest({ path: "/groups?page=1&size=100", token: tokenRef.current });
            setGroups(extractItems(data));
        } catch { setGroups([]); }
        finally { setLoading(false); }
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);



    const loadUsers = useCallback(async () => {
        try {
            const data = await apiRequest({ path: "/users?page=1&size=100", token: tokenRef.current });
            setAllUsers(extractItems(data));
        } catch { setAllUsers([]); }
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    useEffect(() => {
        // Защита от двойного вызова (React StrictMode монтирует дважды)
        if (loadingRef.current) return;
        loadingRef.current = true;
        loadGroups();
        loadUsers();
        return () => { loadingRef.current = false; };
    }, []); // eslint-disable-line react-hooks/exhaustive-deps

    async function handleCreate(e) {
        e.preventDefault();
        const name = newName.trim();
        if (!name) return;
        setCreating(true);
        setCreateError(null);
        try {
            await apiRequest({ path: "/groups", method: "POST", token: tokenRef.current, body: { name } });
            setNewName("");
            setShowCreate(false);
            await loadGroups();
            onGroupsChanged?.(); // обновить списки групп в других местах (фильтры, формы задач и проектов)
        } catch (err) {
            // 409 — группа с таким именем уже есть; текст приходит с сервера
            setCreateError(err.message || "Не удалось создать группу");
        } finally { setCreating(false); }
    }

    return (
        <div className="cl-page">
            <div className="cl-head">
                <div>
                    <h1 className="cl-title">Группы</h1>
                    <div className="cl-sub">
                        {groups.length > 0 ? `${groups.length} групп` : "Нет групп"}
                        {canManage && " · вы можете управлять участниками"}
                    </div>
                </div>
                <div className="cl-actions">
                    {canCreate && (
                        <button className="btn btn-primary" onClick={() => setShowCreate(v => !v)} aria-expanded={showCreate}>
                            <Icon d={ICONS.plus} /> Новая группа
                        </button>
                    )}
                    <button className="btn btn-ghost" onClick={loadGroups} disabled={loading}>
                        <Icon d={ICONS.refresh} /> Обновить
                    </button>
                </div>
            </div>

            {canCreate && showCreate && (
                <div className="card">
                    <form onSubmit={handleCreate} style={{ display: "flex", flexDirection: "column", gap: 10, padding: 12 }}>
                        {createError && <div className="alert">{createError}</div>}
                        <div className="form-group">
                            <label className="form-label">Название группы *</label>
                            <input className="form-input" placeholder="Например, Отдел продаж" maxLength={100} autoFocus
                                value={newName} onChange={e => setNewName(e.target.value)} />
                        </div>
                        <div style={{ display: "flex", gap: 8 }}>
                            <button type="submit" className="btn btn-primary btn-sm" disabled={creating || !newName.trim()}>
                                {creating ? "Создание…" : "Создать"}
                            </button>
                            <button type="button" className="btn btn-ghost btn-sm"
                                onClick={() => { setShowCreate(false); setCreateError(null); setNewName(""); }}>
                                Отмена
                            </button>
                        </div>
                    </form>
                </div>
            )}

                {loading ? (
                    <div className="empty-state"><div className="empty-icon">⏳</div>Загрузка…</div>
                ) : groups.length === 0 ? (
                    <div className="empty-state"><div className="empty-icon">👥</div>Групп нет{canCreate && ". Нажмите «Новая группа», чтобы создать первую."}</div>
                ) : (
                    <div className="pj-grid">
                        {groups.map(g => (
                            <GroupPanel
                                key={g.id}
                                group={g}
                                allUsers={allUsers}
                                token={token}
                                canManage={canManage}
                                canEdit={canCreate}
                                onRefresh={loadGroups}
                                onChanged={onGroupsChanged}
                            />
                        ))}
                    </div>
                )}
        </div>
    );
}


// ─── Calendar Feed Tab ────────────────────────────────────
