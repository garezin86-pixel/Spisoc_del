import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { GroupPanel } from "../components/GroupPanel";
import { GroupsTab } from "./GroupsTab";

const html = role => renderToStaticMarkup(<GroupsTab token="t" currentRole={role} />);

describe("GroupsTab: кнопка «Новая группа»", () => {
    it("администратор видит кнопку создания группы", () => {
        expect(html("admin")).toContain("Новая группа");
    });
    it("менеджер и обычный пользователь её не видят: POST /groups требует роль admin", () => {
        expect(html("manager")).not.toContain("Новая группа");
        expect(html("user")).not.toContain("Новая группа");
    });
});

describe("GroupPanel: переименование и удаление", () => {
    const panel = canEdit => renderToStaticMarkup(
        <GroupPanel group={{ id: 1, name: "Отдел" }} allUsers={[]} token="t" canEdit={canEdit} />);

    it("администратор видит обе кнопки", () => {
        expect(panel(true)).toContain("Переименовать группу");
        expect(panel(true)).toContain("Удалить группу");
    });
    it("остальные их не видят", () => {
        expect(panel(false)).not.toContain("Удалить группу");
    });
});
