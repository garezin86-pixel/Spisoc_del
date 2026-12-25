import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ViewsBar } from "./ViewsBar";
import { emptyGrouping, screenFromLayout, viewLayout } from "./views";

const meta = { columns: [{ key: "a", type: "number" }, { key: "d", type: "date" }] };
const screen = {
    keys: ["a", "d"], layout: { widths: { a: 200, gone: 90 }, freeze: true, aggregate: "avg" }, columnAggs: { a: "max", gone: "min" },
    mode: "groups", grouping: { levels: [{ key: "d", bucket: "year" }], fn: "count" },
};

describe("оформление вида", () => {
    it("сохранённое восстанавливается без потерь, настройки убранных колонок не пишутся", () => {
        const saved = viewLayout(screen);
        expect(saved.widths).toEqual({ a: 200 });
        const restored = screenFromLayout(saved, meta);
        expect(viewLayout({ keys: screen.keys, ...restored })).toEqual(saved);
    });
    it("удалённая колонка молча пропадает, вид без оформления ничего не меняет", () => {
        const restored = screenFromLayout(viewLayout(screen), { columns: [meta.columns[0]] });
        expect(restored.grouping.levels).toEqual([]);
        expect(screenFromLayout(null, meta)).toBeNull();
        expect(emptyGrouping().levels).toEqual([]);
    });
    it("стартовый вид отмечен, есть копирование", () => {
        const views = [{ key: "view:1", name: "Мой", visibility: "private", is_default: true, can_edit: true }];
        const out = renderToStaticMarkup(<ViewsBar views={views} activeKey="view:1" onCopy={() => {}} onToggleDefault={() => {}} />);
        expect(out).toContain("★ Мой");
        expect(out).toContain("Копировать");
    });
});
