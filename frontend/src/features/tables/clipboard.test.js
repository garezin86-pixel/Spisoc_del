import { describe, expect, it } from "vitest";
import { parseClipboard, toClipboardText } from "./clipboard";

describe("parseClipboard", () => {
    it("пусто — нет строк", () => {
        expect(parseClipboard("")).toEqual([]);
        expect(parseClipboard(null)).toEqual([]);
    });
    it("одна ячейка без табуляций и переводов строк", () => {
        expect(parseClipboard("Роутер")).toEqual([["Роутер"]]);
    });
    it("строки и ячейки Excel; хвостовой перевод строки не даёт пустой строки", () => {
        expect(parseClipboard("a\tb\r\nc\td\r\n")).toEqual([["a", "b"], ["c", "d"]]);
        expect(parseClipboard("a\tb\nc\td\n")).toEqual([["a", "b"], ["c", "d"]]);
        expect(parseClipboard("a\tb\nc\td")).toEqual([["a", "b"], ["c", "d"]]);
    });
    it("пустые ячейки сохраняются на своих местах", () => {
        expect(parseClipboard("a\t\tc\n\tb\t")).toEqual([["a", "", "c"], ["", "b", ""]]);
    });
    it("пустая строка в середине остаётся пустой строкой", () => {
        expect(parseClipboard("a\n\nb\n")).toEqual([["a"], [""], ["b"]]);
    });
    it("ячейка в кавычках: табуляция, перевод строки и удвоенная кавычка внутри", () => {
        expect(parseClipboard('"строка 1\nстрока 2"\t"он сказал ""привет"""\t"a\tb"\n')).toEqual([
            ["строка 1\nстрока 2", 'он сказал "привет"', "a\tb"],
        ]);
    });
    it("кавычка в середине ячейки — обычный символ", () => {
        expect(parseClipboard('5" труба\tдюйм')).toEqual([['5" труба', "дюйм"]]);
    });
    it("пустая ячейка в кавычках — пустая ячейка", () => {
        expect(parseClipboard('""\tx\n')).toEqual([["", "x"]]);
        expect(parseClipboard('""')).toEqual([[""]]);
    });
    it("не закрытая кавычка не теряет текст", () => {
        expect(parseClipboard('"не закрыто\tещё')).toEqual([["не закрыто\tещё"]]);
    });
    it("пробелы сохраняются (обрезает разбор значения)", () => {
        expect(parseClipboard("  a \t b")).toEqual([["  a ", " b"]]);
    });
});

describe("toClipboardText", () => {
    it("простой диапазон", () => {
        expect(toClipboardText([["a", "b"], ["c", ""]])).toBe("a\tb\nc\t");
    });
    it("ячейки со специальными символами берутся в кавычки", () => {
        expect(toClipboardText([["a\tb", "c\nd", 'e"f']])).toBe('"a\tb"\t"c\nd"\t"e""f"');
    });
    it("туда и обратно без потерь", () => {
        const matrix = [["a\tb", 'он "да"', ""], ["", "два\nстроки", "x"]];
        expect(parseClipboard(toClipboardText(matrix))).toEqual(matrix);
    });
    it("null и число превращаются в текст", () => {
        expect(toClipboardText([[null, 5, undefined]])).toBe("\t5\t");
    });
});
