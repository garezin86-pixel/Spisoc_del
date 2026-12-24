import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { DataGrid } from "./DataGrid";
import { DuplicatesModal } from "./DuplicatesModal";
import { RulesModal } from "./RulesModal";
import { rulesDraft, rulesPatch } from "./userTables";

const column = { data_type: "number", is_unique: false, min_value: 0, max_value: null };
const meta = [{ key: "c1", label: "Сумма", type: "number", formula: null }, { key: "c2", label: "Итог", type: "number", formula: "MAX({Сумма}; 0)" }];

describe("проверка данных колонки", () => {
    it("без изменений ничего не отправляет", () => {
        expect(rulesPatch(column, rulesDraft(column))).toEqual({ patch: {} });
    });
    it("отправляет изменённое, пустая граница очищается, запятая понимается", () => {
        expect(rulesPatch(column, { unique: true, min: "", max: "10,5" })).toEqual({ patch: { is_unique: true, min_value: null, max_value: 10.5 } });
    });
    it("ловит не число и перевёрнутый диапазон", () => {
        expect(rulesPatch(column, { unique: false, min: "a", max: "" }).error).toBeTruthy();
        expect(rulesPatch(column, { unique: false, min: "5", max: "1" }).error).toBeTruthy();
    });
});

describe("разметка", () => {
    it("значок ƒ есть только у формулы", () => {
        const out = renderToStaticMarkup(<DataGrid columns={meta} items={[{ _id: 1, c1: 1, c2: 1 }]} sort={[]} onSort={() => {}} loading={false} />);
        expect((out.match(/ƒ/g) ?? []).length).toBe(1);
    });
    it("в поиске дубликатов формул нет", () => {
        const out = renderToStaticMarkup(<DuplicatesModal token="t" tableId="1" columns={meta} onClose={() => {}} onShow={() => {}} />);
        expect(out).toContain("Сумма");
        expect(out).not.toContain("Итог");
    });
    it("общие правила видны, а кнопки правки только при праве", () => {
        const shared = [{ id: "s", column: "c1", op: "gt", value: 1, color: "red" }];
        const show = canShare => renderToStaticMarkup(<RulesModal columns={meta} rules={[]} shared={shared} canShare={canShare} onChange={() => {}} onClose={() => {}} />);
        expect(show(false)).toContain("Общие правила");
        expect(show(false)).not.toContain("Удалить общее правило");
        expect(show(true)).toContain("Удалить общее правило");
    });
});
