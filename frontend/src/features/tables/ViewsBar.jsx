import { NO_VIEW, groupViews, isEditableView } from "./views";

// Панель видов над таблицей: выбор вида, «Сохранить вид…», для своего вида — «Обновить», «Переименовать», «Удалить».
// Вид — набор колонок, фильтров и сортировки; открытие вида не стирает сохранённый в браузере выбор колонок.
export function ViewsBar({ views, activeKey, dirty, busy, onSelect, onSaveAs, onUpdate, onRename, onDelete, onCopy, onToggleDefault }) {
    const groups = groupViews(views);
    const active = views.find(v => v.key === activeKey) ?? null;
    const editable = isEditableView(active);
    const option = v => <option key={v.key} value={v.key}>{v.is_default ? "★ " : ""}{v.name}</option>;
    return (
        <div className="tbl-views">
            <label className="tbl-views-label" htmlFor="tbl-view-select">Вид</label>
            <select id="tbl-view-select" className="form-input" value={activeKey ?? NO_VIEW} disabled={busy} onChange={e => onSelect(e.target.value)}>
                <option value={NO_VIEW}>Без вида</option>
                {groups.builtin.length > 0 && <optgroup label="Готовые">{groups.builtin.map(option)}</optgroup>}
                {groups.shared.length > 0 && <optgroup label="Общие">{groups.shared.map(option)}</optgroup>}
                {groups.mine.length > 0 && <optgroup label="Мои">{groups.mine.map(option)}</optgroup>}
            </select>
            {active && dirty && <span className="tbl-views-dirty" title="Настройки изменены после открытия вида">изменён</span>}
            {editable && dirty && <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={onUpdate}>Обновить вид</button>}
            <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={onSaveAs}>Сохранить вид…</button>
            {active && onCopy && <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={onCopy}>Копировать</button>}
            {active && onToggleDefault && (
                <button
                    type="button" className={`btn btn-sm ${active.is_default ? "btn-primary" : "btn-ghost"}`} aria-pressed={Boolean(active.is_default)}
                    title="Открывать этот вид при входе в таблицу" disabled={busy} onClick={onToggleDefault}
                >★ стартовый</button>
            )}
            {editable && <button type="button" className="btn btn-ghost btn-sm" aria-label="Переименовать вид" title="Переименовать" disabled={busy} onClick={onRename}>✎</button>}
            {editable && <button type="button" className="btn btn-ghost btn-sm" aria-label="Удалить вид" title="Удалить вид" disabled={busy} onClick={onDelete}>🗑</button>}
        </div>
    );
}
