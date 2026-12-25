import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { DataGrid } from "./DataGrid";
import { RowFormModal } from "./RowFormModal";
import { fieldsForCopy, fieldsForNewRow, rowValues, rulesDraft, rulesPatch } from "./userTables";

const column = { data_type: "text", is_unique: false, is_required: false, check_mode: "block" };

describe("настройки колонки", () => {
    it("без изменений ничего не отправляет", () => {
        expect(rulesPatch(column, rulesDraft(column))).toEqual({ patch: {} });
    });
    it("отправляет только изменённое и проверяет длину", () => {
        const draft = { ...rulesDraft(column), required: true, defaultValue: " да ", maxLength: "10", checkMode: "warn", description: "Подсказка" };
        expect(rulesPatch(column, draft).patch).toEqual({ is_required: true, default_value: "да", max_length: 10, check_mode: "warn", description: "Подсказка" });
        expect(rulesPatch(column, { ...rulesDraft(column), maxLength: "0" }).error).toBeTruthy();
    });
});

describe("обязательные значения новой строки и копии", () => {
    const columns = [
        { key: "c1", name: "Код", data_type: "text", is_required: true, is_unique: true },
        { key: "c2", name: "Сумма", data_type: "number", is_required: true, default_value: "1" },
        { key: "c3", name: "Заметка", data_type: "text", is_required: false },
    ];
    it("спрашивают только нужное", () => {
        expect(fieldsForNewRow(columns).map(c => c.key)).toEqual(["c1"]);
        expect(fieldsForCopy(columns).map(c => c.key)).toEqual(["c1"]);
        expect(rowValues([columns[1]], { c2: "1,5" })).toEqual({ values: { c2: "1.5" } });
        expect(rowValues([columns[0]], {}).error).toContain("Код");
    });
});

describe("разметка", () => {
    const meta = [{ key: "c1", label: "Код", type: "text", required: true, description: "Подсказка" }];
    it("заголовок показывает обязательность и описание, в строке есть копирование", () => {
        const out = renderToStaticMarkup(
            <DataGrid columns={meta} items={[{ _id: 1, c1: "a" }]} sort={[]} onSort={() => {}} loading={false} onDeleteRow={() => {}} onDuplicateRow={() => {}} />,
        );
        expect(out).toContain("Обязательная колонка");
        expect(out).toContain("Подсказка");
        expect(out).toContain("Дублировать строку 1");
    });
    it("форма строки называет поля", () => {
        const out = renderToStaticMarkup(<RowFormModal title="Новая строка" fields={[{ key: "c1", name: "Код", data_type: "text" }]} onSubmit={() => {}} onClose={() => {}} />);
        expect(out).toContain("Код");
    });
});
