import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { DataGrid } from "./DataGrid";

const columns = [
    { key: "name", label: "Название", type: "text", sortable: true, filterable: true, ops: ["eq"] },
    { key: "amount", label: "Сумма", type: "number", sortable: true, filterable: true, ops: ["eq"] },
    { key: "price", label: "Цена", type: "number", sortable: true, filterable: true, ops: ["eq"] },
];
const items = [{ _id: 1, name: "Роутер", amount: 100, price: 5 }, { _id: 2, name: "ONU", amount: 50, price: 7 }];
const totals = { rows: 2, columns: { amount: { count: 2, sum: 150, avg: 75, min: 50, max: 100 }, price: { count: 2, sum: 12, avg: 6, min: 5, max: 7 } }, currencies: {} };
const grid = props => renderToStaticMarkup(<DataGrid columns={columns} items={items} sort={[]} onSort={() => {}} loading={false} {...props} />);

describe("DataGrid: меню заголовка и итог по колонкам", () => {
    it("без обработчиков меню шапка как раньше: ни кнопки ▾, ни выбора функции", () => {
        const out = grid({ totals });
        expect(out).not.toContain("tbl-colmenu-btn");
        expect(out).not.toContain("tbl-total-fn");
    });
    it("с обработчиками у каждой колонки есть кнопка меню с понятным названием", () => {
        const out = grid({ onSetSort: vi.fn(), onHideColumn: vi.fn() });
        expect((out.match(/tbl-colmenu-btn/g) ?? []).length).toBe(3);
        expect(out).toContain("Меню колонки «Сумма»");
        expect(out).toContain('aria-haspopup="menu"');
    });
    it("у каждой числовой колонки своя функция итога, остальные берут общую", () => {
        const out = grid({ totals, aggregate: "sum", columnAggs: { amount: "max" }, onSetColumnAggregate: vi.fn() });
        const row = out.slice(out.indexOf("tbl-totals-row"));
        expect(row).toContain(">100<"); // Сумма: максимум
        expect(row).toContain(">12<"); // Цена: общая функция, сумма
        expect((row.match(/tbl-total-fn/g) ?? []).length).toBe(2); // выбор функции только у числовых колонок
    });
    it("в выборе функции для колонки отмечена её функция", () => {
        const out = grid({ totals, aggregate: "sum", columnAggs: { amount: "avg" }, onSetColumnAggregate: vi.fn() });
        const select = out.slice(out.indexOf('aria-label="Итог колонки «Сумма»"'));
        expect(select.slice(0, select.indexOf("</select>"))).toMatch(/<option value="avg" selected|selected=""[^>]*value="avg"|value="avg"[^>]*selected/);
    });
});
