import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { AddRelationColumn, lookupTargets } from "./AddRelationColumn";
import { cellDraft, editorKind, parseCellInput, sameValue } from "./cellEdit";
import { DataGrid } from "./DataGrid";
import { toggleRecord } from "./RelationModals";
import { typeLabel } from "./userTables";

const column = { key: "c5", label: "Заказы", type: "relation", editable: true };

describe("связи", () => {
    it("значение — номера записей", () => {
        expect(editorKind(column)).toBe("relation");
        expect(cellDraft(null, column)).toEqual([]);
        expect(parseCellInput(column, "3, 7, 3").value).toEqual([3, 7]);
        expect(parseCellInput(column, "").value).toBeNull();
        expect(parseCellInput(column, "A-1").ok).toBe(false);
        expect(sameValue([], null)).toBe(true);
        expect(typeLabel("lookup")).toBe("Из связанной записи");
    });
    it("одиночная связь заменяет выбор, множественная добавляет", () => {
        const a = { id: 1 }, b = { id: 2 };
        expect(toggleRecord([a], b, false)).toEqual([b]);
        expect(toggleRecord([a], b, true)).toEqual([a, b]);
        expect(toggleRecord([a, b], a, true)).toEqual([b]);
    });
    it("в ячейке названия, а не номера; есть кнопка связей", () => {
        const out = renderToStaticMarkup(<DataGrid columns={[column]} items={[{ _id: 9, c5: [1], c5_name: "A-1" }]} sort={[]} onSort={() => {}} loading={false} onShowLinks={() => {}} />);
        expect(out).toContain("A-1");
        expect(out).toContain("Связи строки 9");
    });
    it("функциям подходят не все колонки", () => {
        const columns = [{ id: 1, data_type: "text" }, { id: 2, data_type: "money" }, { id: 3, data_type: "date" }];
        expect(lookupTargets(columns, "sum").map(c => c.id)).toEqual([2]);
        expect(lookupTargets(columns, "value", true).map(c => c.id)).toEqual([1]);
        expect(lookupTargets(columns, "count")).toEqual([]);
        expect(renderToStaticMarkup(<AddRelationColumn token="t" table={{ id: 1 }} columns={[]} />)).toContain("Связь с другой таблицей");
    });
});
