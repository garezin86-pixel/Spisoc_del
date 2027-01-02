import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { DataGrid } from "./DataGrid";
import { DiscussionBody, fileSize } from "./RowDiscussionModal";
import { RoleSelect, roleOf, withRole } from "./TableAccess";
import { rulesDraft, rulesPatch } from "./userTables";

describe("роли и защита колонок", () => {
    it("роль складывается из двух флагов и обратно", () => {
        expect(["viewer", "editor", "admin"].map(r => roleOf(withRole({ user_id: 1 }, r)))).toEqual(["viewer", "editor", "admin"]);
        expect(renderToStaticMarkup(<RoleSelect entry={{ can_edit: true }} label="Роль" onChange={() => {}} />)).toContain("администратор");
    });
    it("защита колонки уходит в PATCH", () => {
        const column = { data_type: "text", is_locked: false };
        expect(rulesPatch(column, { ...rulesDraft(column), locked: true }).patch).toEqual({ is_locked: true });
    });
});

describe("комментарии и файлы", () => {
    const data = {
        comments: [{ id: 1, author: "a", text: "<b>жирно</b>", created_at: "2026-12-28T10:00:00", can_delete: false }],
        files: [{ id: 2, filename: "a.pdf", file_size: 2048, uploader: "a", can_delete: true }],
    };
    it("текст не превращается в разметку, удаление только при праве", () => {
        const out = renderToStaticMarkup(<DiscussionBody data={data} />);
        expect(out).toContain("&lt;b&gt;");
        expect(out).toContain("Удалить файл a.pdf");
        expect(out).not.toContain(">Удалить<");
        expect(fileSize(2048)).toBe("2 КБ");
    });
    it("кнопка в строке", () => {
        const out = renderToStaticMarkup(<DataGrid columns={[{ key: "c1", label: "A", type: "text" }]} items={[{ _id: 4, c1: "x" }]} sort={[]} onSort={() => {}} loading={false} onShowDiscussion={() => {}} />);
        expect(out).toContain("Комментарии и файлы строки 4");
    });
});
