import { describe, expect, it } from "vitest";
import {
    NO_GROUP_LABEL, canExport, currencyColumns, defaultGroupBy, exportFallbackName, exportPath, groupTitle, groupableColumns,
    reportExportPath, totalIn, validGroupBy,
} from "./reports";

const col = (key, groupable = false) => ({ key, label: key, groupable });
const meta = { columns: [col("title"), col("stage_name", true), col("owner_name", true), col("amount")] };
const noOwner = { columns: [col("title"), col("status", true), col("client_type", true)] };
const total = (currency, sum, count = 1) => ({ currency, sum, count });
const group = (label, totals = [], count = 1) => ({ key: label, label, count, totals });

describe("колонки группировки", () => {
    it("берутся только groupable", () => {
        expect(groupableColumns(meta).map(c => c.key)).toEqual(["stage_name", "owner_name"]);
    });
    it("по умолчанию — менеджер, иначе первая подходящая, иначе ничего", () => {
        expect(defaultGroupBy(meta)).toBe("owner_name");
        expect(defaultGroupBy(noOwner)).toBe("status");
        expect(defaultGroupBy({ columns: [col("title")] })).toBeNull();
    });
    it("выбранная колонка, которой больше нет, заменяется подходящей", () => {
        expect(validGroupBy(meta, "stage_name")).toBe("stage_name");
        expect(validGroupBy(meta, "cf_9")).toBe("owner_name");
        expect(validGroupBy(meta, "amount")).toBe("owner_name"); // не groupable
        expect(validGroupBy(meta, null)).toBe("owner_name");
    });
});

describe("groupTitle", () => {
    it("нет значения — «Не указан»", () => {
        expect(groupTitle({ label: null }, "owner_name")).toBe(NO_GROUP_LABEL);
        expect(groupTitle({}, "owner_name")).toBe(NO_GROUP_LABEL);
    });
    it("значения списков из реестра — по-русски, остальное как есть", () => {
        expect(groupTitle({ label: "won" }, "stage_kind")).toBe("Выиграна");
        expect(groupTitle({ label: "person" }, "client_type")).toBe("Частное лицо");
        expect(groupTitle({ label: "blacklisted" }, "status")).toBe("Чёрный список");
        expect(groupTitle({ label: "won" }, "cf_9")).toBe("won"); // то же слово в своём поле не переименовываем
        expect(groupTitle({ label: "Иван" }, "owner_name")).toBe("Иван");
        expect(groupTitle({ label: "Да" }, "cf_1")).toBe("Да");
    });
});

describe("колонки валют", () => {
    it("объединение по группам и итогу, по алфавиту, без повторов", () => {
        const report = {
            groups: [group("a", [total("USD", 1), total("UAH", 2)]), group("b", [total("EUR", 3), total("USD", 4)])],
            total: group("Итого", [total("UAH", 2), total("USD", 5), total("EUR", 3)]),
        };
        expect(currencyColumns(report)).toEqual(["EUR", "UAH", "USD"]);
    });
    it("нет сумм — нет колонок", () => {
        expect(currencyColumns({ groups: [group("a")], total: group("Итого") })).toEqual([]);
    });
    it("сумма группы в валюте или null", () => {
        const g = group("a", [total("USD", 10, 2)]);
        expect(totalIn(g, "USD")).toEqual(total("USD", 10, 2));
        expect(totalIn(g, "UAH")).toBeNull();
    });
});

describe("право на выгрузку", () => {
    it("таблицы CRM — admin и manager, свои таблицы — любой, кто их видит", () => {
        expect(canExport({ source: "deals", canManage: false })).toBe(false);
        expect(canExport({ source: "deals", canManage: true })).toBe(true);
        expect(canExport({ source: "uct_5", canManage: false })).toBe(true);
    });
});

describe("адреса выгрузки", () => {
    const parse = path => { const [p, q] = path.split("?"); return { p, params: new URLSearchParams(q) }; };
    it("таблица: колонки, фильтры и сортировка уходят как на экране", () => {
        const filters = [{ field: "stage_kind", op: "eq", value: "won" }];
        const sort = [{ field: "amount", direction: "desc" }];
        const { p, params } = parse(exportPath("deals", { keys: ["title", "amount"], filters, sort }));
        expect(p).toBe("/tables/deals/export");
        expect(params.get("columns")).toBe("title,amount");
        expect(JSON.parse(params.get("filters"))).toEqual(filters);
        expect(JSON.parse(params.get("sort"))).toEqual(sort);
    });
    it("без условий — без лишних параметров", () => {
        expect(exportPath("clients", { keys: [], filters: [], sort: [] })).toBe("/tables/clients/export");
    });
    it("источник с особыми символами экранируется", () => {
        expect(exportPath("uct_5", { keys: ["c1"], filters: [], sort: [] })).toBe("/tables/uct_5/export?columns=c1");
        expect(exportPath("a/b", { keys: [], filters: [], sort: [] })).toBe("/tables/a%2Fb/export");
    });
    it("сводка: колонка группировки и фильтры", () => {
        const { p, params } = parse(reportExportPath("deals", { groupBy: "owner_name", filters: [{ field: "x", op: "eq", value: "я" }] }));
        expect(p).toBe("/tables/deals/report/export");
        expect(params.get("group_by")).toBe("owner_name");
        expect(JSON.parse(params.get("filters"))).toEqual([{ field: "x", op: "eq", value: "я" }]);
        expect(reportExportPath("deals", { groupBy: "owner_name", filters: [] })).toBe("/tables/deals/report/export?group_by=owner_name");
    });
    it("имя файла по умолчанию", () => {
        expect(exportFallbackName("deals")).toBe("table_deals.csv");
        expect(exportFallbackName("deals", true)).toBe("report_deals.csv");
    });
});
