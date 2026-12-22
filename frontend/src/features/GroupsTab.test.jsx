import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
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
