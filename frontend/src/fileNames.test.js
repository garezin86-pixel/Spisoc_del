import { readdirSync } from "node:fs";
import { extname, join, parse } from "node:path";
import { describe, expect, it } from "vitest";

// Windows и macOS не различают регистр в именах файлов: `ColumnMenu.jsx` и `columnMenu.js` для них один и тот же
// модуль, и импорт `./ColumnMenu` находит не тот файл. Linux (и наши тесты) это не замечают, поэтому проверяем явно.
const MODULE_EXTENSIONS = new Set([".js", ".jsx", ".mjs", ".ts", ".tsx"]);

function modules(dir) {
    return readdirSync(dir, { withFileTypes: true }).flatMap(entry => {
        const path = join(dir, entry.name);
        if (entry.isDirectory()) return entry.name === "node_modules" ? [] : modules(path);
        return MODULE_EXTENSIONS.has(extname(entry.name)) ? [path] : [];
    });
}

describe("имена файлов", () => {
    it("в одной папке нет модулей с одинаковым именем без учёта регистра (ColumnMenu.jsx и columnMenu.js)", () => {
        const seen = new Map();
        const clashes = [];
        for (const path of modules("src")) {
            const { dir, name } = parse(path);
            const key = `${dir}/${name.toLowerCase()}`;
            if (seen.has(key)) clashes.push([seen.get(key), path]);
            else seen.set(key, path);
        }
        expect(clashes).toEqual([]);
    });
});
