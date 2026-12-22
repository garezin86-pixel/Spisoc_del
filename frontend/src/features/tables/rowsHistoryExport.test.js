import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../api", () => ({ apiRequest: vi.fn(async () => ({})) }));
import { apiRequest } from "../../api";
import { canUndo, commit, describeEntry, emptyHistory, peek, record, rowsAction } from "./history";
import { EXPORT_FORMATS, exportFallbackName, exportPath, reportExportPath } from "./reports";
import { restoreUserRow } from "./tablesApi";

beforeEach(() => apiRequest.mockClear());
const add = id => ({ kind: "rows", op: "add", label: "добавление строки", rowIds: [id] });
const del = id => ({ kind: "rows", op: "delete", label: "удаление строки", rowIds: [id] });

describe("история: добавление и удаление строк", () => {
    it("запись попадает в историю и отменяется, но пустая запись — нет", () => {
        const h = record(emptyHistory(), add(7));
        expect(canUndo(h)).toBe(true);
        expect(peek(h, "undo")).toEqual(add(7));
        expect(record(emptyHistory(), { kind: "rows", op: "add", label: "x", rowIds: [] }).past).toEqual([]);
    });
    it("отмена добавления и повтор удаления удаляют строку, отмена удаления и повтор добавления возвращают её", () => {
        expect(rowsAction(add(1), "undo")).toBe("delete");
        expect(rowsAction(add(1), "redo")).toBe("restore");
        expect(rowsAction(del(1), "undo")).toBe("restore");
        expect(rowsAction(del(1), "redo")).toBe("delete");
    });
    it("цепочка отмена → повтор возвращает запись в прежний стек, а новое действие стирает «повторить»", () => {
        let h = record(emptyHistory(), add(1));
        h = record(h, del(2));
        h = commit(h, "undo");
        expect(peek(h, "redo")).toEqual(del(2));
        h = commit(h, "redo");
        expect(h.past).toHaveLength(2);
        h = commit(h, "undo");
        h = record(h, add(3));
        expect(h.future).toEqual([]);
    });
    it("подпись для подсказки на кнопке", () => {
        expect(describeEntry(add(1))).toBe("добавление строки");
        expect(describeEntry({ ...del(1), rowIds: [1, 2, 3] })).toBe("удаление строки (строк: 3)");
    });
    it("API возврата строки: POST …/rows/{id}/restore", async () => {
        await restoreUserRow("t", 4, 12);
        expect(apiRequest).toHaveBeenCalledWith({ path: "/user-custom-tables/4/rows/12/restore", method: "POST", token: "t" });
    });
});

describe("выгрузка XLSX и CSV", () => {
    const base = { keys: ["a", "b"], filters: [], sort: [] };
    it("CSV остаётся по умолчанию и в адрес не попадает; XLSX — format=xlsx", () => {
        expect(exportPath("uct_5", base)).toBe("/tables/uct_5/export?columns=a%2Cb");
        expect(exportPath("uct_5", { ...base, format: "xlsx" })).toBe("/tables/uct_5/export?columns=a%2Cb&format=xlsx");
    });
    it("в выгрузку уходит поиск с экрана (без пробелов по краям), пустой поиск — нет", () => {
        expect(new URLSearchParams(exportPath("c", { ...base, search: "  ромашка " }).split("?")[1]).get("search")).toBe("ромашка");
        expect(exportPath("c", { ...base, search: "   " })).not.toContain("search");
    });
    it("сводка: XLSX по запросу", () => {
        expect(reportExportPath("deals", { groupBy: "stage", filters: [] })).toBe("/tables/deals/report/export?group_by=stage");
        expect(reportExportPath("deals", { groupBy: "stage", filters: [], format: "xlsx" })).toContain("format=xlsx");
    });
    it("имя файла по умолчанию получает нужное расширение", () => {
        expect(exportFallbackName("uct_5")).toBe("table_uct_5.csv");
        expect(exportFallbackName("uct_5", false, "xlsx")).toBe("table_uct_5.xlsx");
        expect(exportFallbackName("deals", true, "xlsx")).toBe("report_deals.xlsx");
        expect(exportFallbackName("deals", true, "странный")).toBe("report_deals.csv");
        expect(Object.keys(EXPORT_FORMATS)).toEqual(["csv", "xlsx"]);
    });
});
