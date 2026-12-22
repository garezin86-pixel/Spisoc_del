import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../api", () => ({ apiRequest: vi.fn(async () => ({})) }));
import { apiRequest } from "../../api";
import { getRows, getTotals, setFills } from "./tablesApi";

beforeEach(() => apiRequest.mockClear());

describe("Smart Tables API: поиск, итоги, заливка", () => {
    it("getRows передаёт поиск серверу", async () => {
        await getRows("t", "clients", { columns: ["name"], search: "ромашка", page: 1, size: 50 });
        expect(apiRequest.mock.calls[0][0].path).toMatch(/^\/tables\/clients\/rows\?.*search=%D1%80%D0%BE%D0%BC%D0%B0%D1%88%D0%BA%D0%B0/);
    });
    it("getTotals идёт на /totals с теми же колонками, фильтрами и поиском", async () => {
        const filters = [{ field: "stage_kind", op: "eq", value: "won" }];
        await getTotals("t", "deals", { columns: ["amount", "name"], filters, search: "x" });
        const { path, token } = apiRequest.mock.calls[0][0];
        expect(token).toBe("t");
        expect(path.startsWith("/tables/deals/totals?")).toBe(true);
        const qs = new URLSearchParams(path.split("?")[1]);
        expect(qs.get("columns")).toBe("amount,name");
        expect(JSON.parse(qs.get("filters"))).toEqual(filters);
        expect(qs.get("search")).toBe("x");
    });
    it("setFills отправляет PUT /fills со списком ячеек; null снимает заливку", async () => {
        const cells = [{ row_id: 5, field: "name", color: "red" }, { row_id: 6, field: "name", color: null }];
        await setFills("t", "uct_3", cells);
        expect(apiRequest).toHaveBeenCalledWith({ path: "/tables/uct_3/fills", method: "PUT", token: "t", body: { cells } });
    });
});
