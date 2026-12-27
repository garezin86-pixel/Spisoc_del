import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { DataGrid } from "./DataGrid";
import { RulesModal } from "./RulesModal";
import { describeRule, normalizeRule, rowStyler, ruleCoverage } from "./conditional";
import { loadDensity, rowPosition, screenShortcut } from "./viewPrefs";

const columns = [{ key: "a", label: "Сумма", type: "number" }, { key: "b", label: "Имя", type: "text" }];
const row = { _id: 1, a: 10, b: "x" };

describe("правила: строка, текст, жирный", () => {
    const whole = { id: "r", column: "a", op: "gt", value: 5, target: "row", color: "red", bold: true };
    const cell = { id: "c", column: "b", op: "eq", value: "x", textColor: "green", color: "blue" };

    it("правило строки красит все колонки, правило ячейки сильнее", () => {
        const style = rowStyler([whole, cell], columns)(row);
        expect(style(columns[0])).toEqual({ color: "red", textColor: null, bold: true });
        expect(style(columns[1])).toEqual({ color: "blue", textColor: "green", bold: true });
        expect(rowStyler([whole], columns)({ a: 1 })(columns[1])).toEqual({ color: null, textColor: null, bold: false });
    });
    it("оформление можно задать без фона, совсем без него — нельзя", () => {
        const raw = { column: "a", op: "gt", value: "1", color: "", textColor: "", bold: true };
        expect(normalizeRule(raw, columns).rule).toMatchObject({ bold: true });
        expect(normalizeRule({ ...raw, bold: false }, columns).ok).toBe(false);
        expect(describeRule(whole, columns)).toContain("жирный, вся строка");
    });
    it("в гриде появляются классы", () => {
        const out = renderToStaticMarkup(<DataGrid columns={columns} items={[row]} sort={[]} onSort={() => {}} loading={false} rules={[whole, cell]} />);
        expect(out).toContain("tbl-fill-red");
        expect(out).toContain("tbl-text-green");
        expect(out).toContain("tbl-bold");
    });
    it("считает подходящие строки и ручную заливку поверх них", () => {
        const items = [{ _id: 1, a: 10 }, { _id: 2, a: 1 }, { _id: 3, a: null }];
        expect(ruleCoverage(whole, columns, items, { 1: { a: "blue" } })).toEqual({ found: 1, painted: 1 });
        expect(ruleCoverage({ ...whole, op: "empty" }, columns, items, {})).toEqual({ found: 1, painted: 0 });
    });
    it("правило можно изменить", () => {
        const out = renderToStaticMarkup(<RulesModal columns={columns} rules={[whole]} onChange={() => {}} onClose={() => {}} />);
        expect(out).toContain("Изменить правило");
    });
});

describe("удобство", () => {
    it("переход по номеру", () => {
        expect(rowPosition("51", 120, 50)).toEqual({ page: 2, index: 0 });
        expect(rowPosition("0", 120, 50)).toBeNull();
        expect(rowPosition("121", 120, 50)).toBeNull();
        expect(rowPosition("abc", 120, 50)).toBeNull();
    });
    it("клавиши не зависят от раскладки, плотность по умолчанию обычная", () => {
        expect(screenShortcut({ altKey: true, code: "KeyF", key: "а" })).toBe("fullscreen");
        expect(screenShortcut({ altKey: true, ctrlKey: true, code: "KeyF" })).toBeNull();
        expect(loadDensity({ getItem: () => "x" })).toBe("normal");
    });
});
