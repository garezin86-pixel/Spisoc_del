import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ManageTableModal } from "./ManageTableModal";
import { SelectionModal } from "./TableSourceModals";
import { groupTables, loadOrder, moveTable, sortByOrder } from "./tableList";

const items = [{ key: "uct_1", label: "Обзвон" }, { key: "uct_2", label: "Оплаты", folder: "Финансы" }, { key: "uct_3", label: "Склад" }];

describe("список своих таблиц", () => {
    it("папки, поиск и личный порядок", () => {
        expect(groupTables(items, ["uct_3"]).map(g => [g.folder, g.items.map(i => i.key)])).toEqual([["", ["uct_3", "uct_1"]], ["Финансы", ["uct_2"]]]);
        expect(groupTables(items, [], "финанс")[0].items[0].key).toBe("uct_2");
        expect(sortByOrder(items, []).map(i => i.key)).toEqual(["uct_1", "uct_2", "uct_3"]);
    });
    it("перемещение идёт внутри папки", () => {
        expect(moveTable(items, [], "uct_3", -1)).toEqual(["uct_3", "uct_2", "uct_1"]);
        expect(moveTable(items, [], "uct_2", -1)).toEqual(["uct_1", "uct_2", "uct_3"]);
        expect(loadOrder({ getItem: () => "{" })).toEqual([]);
    });
});

describe("окна управления", () => {
    const table = { id: 1, name: "Т", can_manage: false };
    it("без права управления доступна только копия", () => {
        const out = renderToStaticMarkup(<ManageTableModal token="t" table={table} onClose={() => {}} />);
        expect(out).toContain("Копировать");
        expect(out).not.toContain("В архив");
        expect(renderToStaticMarkup(<ManageTableModal token="t" table={{ ...table, can_manage: true }} onClose={() => {}} />)).toContain("Журнал операций");
    });
    it("выборка объясняет, что это ссылки", () => {
        const out = renderToStaticMarkup(<SelectionModal token="t" source="clients" total={7} filters={[]} columns={[]} onClose={() => {}} />);
        expect(out).toContain("ссылки");
    });
});
