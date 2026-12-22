import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { DataGrid } from "./DataGrid";
import { emptyLayout } from "./layout";
import { buildRowsQuery, buildTotalsQuery } from "./tableLogic";

const col = (key, type = "text", extra = {}) => ({ key, label: key, type, sortable: true, filterable: true, ops: ["eq"], ...extra });
const columns = [col("name", "text", { label: "Название" }), col("amount", "number", { label: "Сумма" })];
const items = [{ _id: 1, name: "Роутер", amount: 100 }, { _id: 2, name: "ONU", amount: 50 }];
const grid = props => renderToStaticMarkup(<DataGrid columns={columns} items={items} sort={[]} onSort={() => {}} loading={false} {...props} />);

describe("поиск в запросах", () => {
    it("строки и итоги получают одну и ту же строку поиска без лишних пробелов", () => {
        expect(new URLSearchParams(buildRowsQuery({ columns: ["name"], search: "  роутер " })).get("search")).toBe("роутер");
        expect(new URLSearchParams(buildTotalsQuery({ columns: ["name"], search: "роутер" })).get("search")).toBe("роутер");
    });
    it("пустой поиск в запрос не попадает, а итоги не получают страницу и сортировку", () => {
        expect(new URLSearchParams(buildRowsQuery({ search: "   " })).has("search")).toBe(false);
        const totals = new URLSearchParams(buildTotalsQuery({ columns: ["amount"], filters: [{ field: "a", op: "eq", value: 1 }] }));
        expect(totals.get("columns")).toBe("amount");
        expect(totals.has("page") || totals.has("sort") || totals.has("size")).toBe(false);
    });
});

describe("DataGrid: итоговая строка", () => {
    const totals = { rows: 2, columns: { amount: { count: 2, sum: 150, avg: 75, min: 50, max: 100 } }, currencies: {} };
    it("показывает итог выбранной функции под числовой колонкой и подпись в первой ячейке", () => {
        const sum = grid({ totals, aggregate: "sum" });
        expect(sum).toContain("tbl-totals-row");
        expect(sum).toContain(">150<");
        expect(sum).toContain("Итого");
        expect(grid({ totals, aggregate: "max" })).toContain(">100<");
        expect(grid({ totals, aggregate: "avg" })).toContain(">75<");
    });
    it("без итогов строки нет", () => {
        expect(grid({ totals: null })).not.toContain("tbl-totals-row");
    });
});

describe("DataGrid: ширина и закрепление колонок", () => {
    it("без раскладки таблица как раньше: ни colgroup, ни ручек, ни закрепления", () => {
        const out = grid({});
        expect(out).not.toContain("<colgroup");
        expect(out).not.toContain("tbl-resize");
        expect(out).not.toContain("tbl-frozen");
    });
    it("с сохранённой шириной появляются colgroup и фиксированная раскладка", () => {
        const out = grid({ layout: { ...emptyLayout(), widths: { name: 300, amount: 120 } }, onResizeColumn: vi.fn() });
        expect(out).toContain("<colgroup");
        expect(out).toContain("width:300px");
        expect(out).toContain("is-sized");
        expect(out).toContain("tbl-resize");
    });
    it("закрепляется только первая колонка: и в заголовке, и в ячейках, и в итогах", () => {
        const out = grid({ layout: { ...emptyLayout(), freeze: true }, totals: { rows: 2, columns: { amount: { sum: 150 } }, currencies: {} } });
        expect(out).toContain("has-frozen");
        expect((out.match(/tbl-frozen/g) ?? []).length).toBe(1 + items.length + 1); // шапка + строки + итоги
    });
});

describe("DataGrid: заливка ячеек", () => {
    it("красит только нужные ячейки и игнорирует цвет не из палитры", () => {
        const out = grid({ fills: { 1: { amount: "green" }, 2: { name: "не-цвет" } } });
        expect(out).toContain("tbl-fill-green");
        expect((out.match(/tbl-fill-/g) ?? []).length).toBe(1);
    });
    it("панель цветов видна только тем, кто вправе красить", () => {
        expect(grid({ canFill: true, onFill: () => {} })).toContain("tbl-fillbar");
        expect(grid({ canFill: false, onFill: () => {} })).not.toContain("tbl-fillbar");
        expect(grid({ canFill: true })).not.toContain("tbl-fillbar");
    });
    it("в панели семь цветов и снятие заливки; без выделения они недоступны", () => {
        const out = grid({ canFill: true, onFill: () => {} });
        expect((out.match(/tbl-swatch/g) ?? []).length).toBe(7);
        expect(out).toContain("Снять заливку");
        expect(out).toContain("выберите ячейку");
    });
});
