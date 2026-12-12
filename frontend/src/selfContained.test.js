import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Приложение разворачивают у себя, иногда без доступа в интернет: шрифты и скрипты должны лежать в сборке.
describe("самодостаточность страницы", () => {
    const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");

    it("index.html не ссылается на внешние шрифты и стили", () => {
        expect(html).not.toMatch(/fonts\.(googleapis|gstatic)\.com/);
        expect(html).not.toMatch(/<link[^>]+rel="stylesheet"[^>]+href="https?:/);
    });

    it("шрифт Inter подключён из пакета, а в стилях указано его имя", () => {
        const main = readFileSync(new URL("./main.jsx", import.meta.url), "utf8");
        const css = readFileSync(new URL("./styles.css", import.meta.url), "utf8");
        expect(main).toContain("@fontsource-variable/inter");
        expect(css).toContain("'Inter Variable'");
        expect(css).not.toMatch(/font-family:\s*'Inter',\s*sans-serif/); // старое имя без запасного варианта
    });
});
