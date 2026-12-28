// @vitest-environment node
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

// Один и тот же класс, объявленный дважды «целиком», молча меняет чужой элемент: так сломалось меню «Колонки».
describe("стили таблиц", () => {
    it("у каждого одиночного класса одно основное правило", () => {
        const css = readFileSync(fileURLToPath(new URL("./tables.css", import.meta.url)), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
        const names = [...css.matchAll(/^(\.[\w-]+)\s*\{/gm)].map(m => m[1]);
        expect(names.filter((n, i) => names.indexOf(n) !== i)).toEqual([]);
    });
});
