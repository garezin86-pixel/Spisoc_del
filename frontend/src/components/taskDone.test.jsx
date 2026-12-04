import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { DashboardTab } from "../features/DashboardTab";
import { KanbanCard } from "./KanbanCard";
import { TaskCard } from "./TaskCard";
import { TaskRow } from "./TaskRow";

// Задача так, как её отдаёт API после загрузки страницы: есть `status`, поля `is_done` нет.
const past = new Date(Date.now() - 3 * 86400000).toISOString();
const task = (status, extra = {}) => ({
    id: 7, title: "Починить роутер", status, priority: "medium", deadline: past, tags: [], checklist_items: [],
    author: { id: 1, username: "a" }, user: { id: 2, username: "b" }, group: null, ...extra,
});

describe("TaskRow", () => {
    const html = status => renderToStaticMarkup(<TaskRow task={task(status)} onToggleStatus={() => {}} onToggleExpand={() => {}} />);
    it("готовая задача оформлена как завершённая и не помечена просроченной", () => {
        const out = html("done");
        expect(out).toMatch(/class="tr-item done"/);
        expect(out).not.toMatch(/overdue/);
    });
    it("открытая задача не оформлена как готовая и просрочена", () => {
        const out = html("todo");
        expect(out).not.toMatch(/tr-item[^"]*done/);
        expect(out).toMatch(/overdue/);
    });
});

describe("TaskCard", () => {
    const html = (status, extra = {}) => renderToStaticMarkup(
        <TaskCard task={task(status)} groups={[]} users={[]} token="t" allTags={[]} currentUserId={1} currentRole="admin" onToggle={() => {}} {...extra} />,
    );
    it("готовая задача: класс завершённой карточки и нет «Просрочено»", () => {
        const out = html("done");
        expect(out).toMatch(/done-card/);
        expect(out).not.toContain("Просрочено");
    });
    it("открытая задача: обычная карточка, просрочка видна", () => {
        const out = html("in_progress");
        expect(out).not.toMatch(/done-card/);
        expect(out).toContain("Просрочено");
    });
    it("свёрнутая карточка: готовая — галочка и зачёркнутое название, открытая — песочные часы", () => {
        const done = html("done", { collapsible: true });
        expect(done).toContain("✅");
        expect(done).toMatch(/line-through/);
        const open = html("todo", { collapsible: true });
        expect(open).toContain("⏳");
        expect(open).not.toMatch(/line-through/);
    });
});

describe("KanbanCard", () => {
    const html = status => renderToStaticMarkup(<KanbanCard task={task(status)} col={status} onDragStart={() => {}} onDragEnd={() => {}} onChangeStatus={() => {}} />);
    it("просрочка (красный срок) показывается только у незавершённых задач", () => {
        expect(html("review")).toContain("var(--red)");
        expect(html("done")).not.toContain("var(--red)");
    });
});

describe("DashboardTab", () => {
    // `/users/{id}/stats` отдаёт последние задачи со статусом, без is_done
    const stats = { total: 2, done: 1, pending: 1, a_total: 0, a_done: 0, tasks: [
        { id: 1, title: "Готовая", status: "done", priority: "medium", deadline: null },
        { id: 2, title: "Открытая", status: "todo", priority: "medium", deadline: null },
    ] };
    it("последние задачи: готовая с галочкой и зачёркнутая, открытая — нет", () => {
        const out = renderToStaticMarkup(<DashboardTab stats={stats} loading={false} username="u" role="user" token="t" />);
        const done = out.match(/<div class="st-task">(?:(?!<div class="st-task">).)*Готовая/s)?.[0] ?? "";
        const open = out.match(/<div class="st-task">(?:(?!<div class="st-task">).)*Открытая/s)?.[0] ?? "";
        expect(done).toContain("✅");
        expect(done).toMatch(/st-task-title done/);
        expect(open).toContain("⏳");
        expect(open).not.toMatch(/st-task-title done/);
    });
});
