import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { TableView } from "./TableView";

// Регрессия: «Не удалось показать этот экран» на вкладке «Таблицы». Ошибка в теле компонента (например, константа
// используется раньше объявления) ломает экран целиком, а юнит-тесты чистой логики этого не видят.
describe("TableView", () => {
    it.each(["clients", "deals", "uct_5"])("первый рендер источника %s не падает и показывает загрузку", source => {
        const out = renderToStaticMarkup(<TableView token="t" source={source} canManage />);
        expect(out).toContain("Загрузка");
    });
});
