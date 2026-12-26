import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { FormulaInput } from "./FormulaInput";
import { ALL_FUNCTIONS, currentCall } from "./formulaHelp";
import { formulaSuggestions } from "./userTables";

const columns = [
    { id: 1, name: "Цена", data_type: "number" },
    { id: 2, name: "Город", data_type: "text" },
    { id: 3, name: "Метки", data_type: "multiselect" },
];

describe("подсказки формулы", () => {
    it("внутри скобки предлагают колонки, списки из нескольких значений — нет", () => {
        expect(formulaSuggestions("IF({Це", columns)).toEqual([{ label: "Цена", value: "IF({Цена}" }]);
        expect(formulaSuggestions("{", columns).map(s => s.label)).toEqual(["Цена", "Город"]);
    });
    it("по буквам предлагают функции, в кавычках — ничего", () => {
        expect(formulaSuggestions("1 + CON", columns)).toEqual([{ label: "CONCAT", value: "1 + CONCAT(" }]);
        expect(formulaSuggestions('IF({Цена} > 0; "CON', columns)).toEqual([]);
    });
    it("без набранного показывает все колонки", () => {
        const out = renderToStaticMarkup(<FormulaInput value="" onChange={() => {}} columns={columns} label="Ф" />);
        expect(out).toContain("{Цена}");
        expect(out).not.toContain("{Метки}");
    });
});

describe("справка по формулам", () => {
    it("знает, внутри какой функции и на каком аргументе курсор", () => {
        expect(currentCall('IF({a;b} > 0; "x;(")')).toBeNull();
        expect(currentCall("IF(ROUND({Цена}; 2) > 1; ")).toMatchObject({ name: "IF", argument: 1 });
        expect(currentCall("ЕСЛИ(И({a}; ")).toMatchObject({ name: "AND", argument: 1 });
        expect(currentCall('CONCAT("(";')).toMatchObject({ name: "CONCAT", argument: 1 });
    });
    it("подсказывает и по-русски", () => {
        expect(formulaSuggestions("СЦЕ", columns)).toEqual([{ label: "СЦЕПИТЬ", value: "СЦЕПИТЬ(" }]);
    });
    it("показывает все функции с примерами", () => {
        const out = renderToStaticMarkup(<FormulaInput value="ROUND(" onChange={() => {}} columns={columns} label="Ф" />);
        for (const f of ALL_FUNCTIONS) expect(out).toContain(f.signature.replace(/"/g, "&quot;"));
        expect(out).toContain("ROUND(число; знаков)");
    });
});
