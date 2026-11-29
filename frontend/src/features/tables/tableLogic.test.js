import { describe, expect, it } from "vitest";
import {
    buildRowsQuery, columnsByKeys, describeFilter, filterableColumns, formatCell, loadColumnPrefs, loadLastSource, makeFilter,
    moveColumn, nextSort, opLabel, opsFor, parseFilterValue, saveColumnPrefs, saveLastSource, sortDirection, toggleColumn,
    visibleColumnKeys,
} from "./tableLogic";

const col = (key, type = "text", extra = {}) => ({ key, label: key, type, filterable: true, ops: ["eq"], ...extra });

function fakeStorage(initial = {}) {
    const data = { ...initial };
    return {
        getItem: k => (k in data ? data[k] : null),
        setItem: (k, v) => { data[k] = String(v); },
        removeItem: k => { delete data[k]; },
        data,
    };
}

describe("buildRowsQuery", () => {
    it("кладёт колонки списком, а фильтры и сортировку JSON-ом", () => {
        const qs = new URLSearchParams(buildRowsQuery({
            columns: ["name", "phone"],
            filters: [{ field: "status", op: "eq", value: "active" }],
            sort: [{ field: "name", direction: "desc" }],
            page: 3,
            size: 20,
        }));
        expect(qs.get("columns")).toBe("name,phone");
        expect(JSON.parse(qs.get("filters"))).toEqual([{ field: "status", op: "eq", value: "active" }]);
        expect(JSON.parse(qs.get("sort"))).toEqual([{ field: "name", direction: "desc" }]);
        expect(qs.get("page")).toBe("3");
        expect(qs.get("size")).toBe("20");
    });

    it("не отправляет пустые параметры", () => {
        const qs = new URLSearchParams(buildRowsQuery({ columns: [], filters: [], sort: [] }));
        expect([...qs.keys()].sort()).toEqual(["page", "size"]);
        expect(qs.get("page")).toBe("1");
    });

    it("сохраняет кириллицу и запятые внутри значений", () => {
        const qs = new URLSearchParams(buildRowsQuery({ filters: [{ field: "name", op: "contains", value: "Ромашка, ООО" }] }));
        expect(JSON.parse(qs.get("filters"))[0].value).toBe("Ромашка, ООО");
    });
});

describe("сортировка", () => {
    it("клик по заголовку: по возрастанию, по убыванию, сброс", () => {
        let sort = [];
        sort = nextSort(sort, "name");
        expect(sort).toEqual([{ field: "name", direction: "asc" }]);
        sort = nextSort(sort, "name");
        expect(sort).toEqual([{ field: "name", direction: "desc" }]);
        sort = nextSort(sort, "name");
        expect(sort).toEqual([]);
    });

    it("другая колонка начинает с возрастания, а не наследует направление", () => {
        expect(nextSort([{ field: "name", direction: "desc" }], "amount")).toEqual([{ field: "amount", direction: "asc" }]);
    });

    it("sortDirection отвечает только про свою колонку", () => {
        const sort = [{ field: "name", direction: "desc" }];
        expect(sortDirection(sort, "name")).toBe("desc");
        expect(sortDirection(sort, "phone")).toBeNull();
        expect(sortDirection([], "name")).toBeNull();
    });
});

describe("formatCell", () => {
    it("пустые значения дают пустую строку, а ноль и false — нет", () => {
        for (const v of [null, undefined, ""]) expect(formatCell(v, col("x"))).toBe("");
        expect(formatCell(0, col("x", "number"))).toBe("0");
        expect(formatCell(false, col("x", "boolean"))).toBe("Нет");
    });

    it("флажок, дата и время", () => {
        expect(formatCell(true, col("x", "boolean"))).toBe("Да");
        expect(formatCell("2026-11-21", col("x", "date"))).toBe("21.11.2026");
        expect(formatCell("2026-11-21T10:30:00+00:00", col("x", "datetime"), { timeZone: "UTC" })).toBe("21.11.2026, 10:30");
        expect(formatCell("не дата", col("x", "datetime"))).toBe("не дата");
    });

    it("числа: разряды у сумм, но не у номеров и id", () => {
        expect(formatCell(1234.5, col("amount", "number"))).toMatch(/^1\s234,5$/u);
        expect(formatCell(1234567, col("id", "number"))).toBe("1234567");
        expect(formatCell(1234567, col("client_id", "number"))).toBe("1234567");
        expect(formatCell(77, col("c12_x", "client"))).toBe("77");
        expect(formatCell(0.12345, col("price", "number"))).toBe("0,1235"); // до 4 знаков, как хранит сервер
    });

    it("текст и список показываются как есть", () => {
        expect(formatCell("Новый", col("status", "select"))).toBe("Новый");
        expect(formatCell("Роутер", col("name"))).toBe("Роутер");
    });
});

describe("фильтры: разбор значения", () => {
    it("пусто / не пусто не требуют значения", () => {
        expect(parseFilterValue(col("x"), "is_null", "что угодно")).toEqual({ ok: true, value: undefined });
        expect(makeFilter(col("x"), "not_null", undefined)).toEqual({ field: "x", op: "not_null" });
    });

    it("число принимает запятую и пробелы, отвергает текст", () => {
        const c = col("amount", "number");
        expect(parseFilterValue(c, "gte", "1 234,5")).toEqual({ ok: true, value: 1234.5 });
        expect(parseFilterValue(c, "gte", "abc").ok).toBe(false);
        expect(parseFilterValue(c, "gte", "").ok).toBe(false);
        expect(parseFilterValue(c, "gte", "Infinity").ok).toBe(false);
    });

    it("id связей — только целые числа", () => {
        for (const type of ["user", "client", "deal"]) {
            expect(parseFilterValue(col("x", type), "eq", "42")).toEqual({ ok: true, value: 42 });
            expect(parseFilterValue(col("x", type), "eq", "4,5").ok).toBe(false);
        }
    });

    it("флажок, дата и значение списка", () => {
        expect(parseFilterValue(col("x", "boolean"), "eq", "false")).toEqual({ ok: true, value: false });
        expect(parseFilterValue(col("x", "boolean"), "eq", "").ok).toBe(false);
        expect(parseFilterValue(col("x", "date"), "lt", "2026-11-21")).toEqual({ ok: true, value: "2026-11-21" });
        expect(parseFilterValue(col("x", "date"), "lt", "21.11.2026").ok).toBe(false);
        const select = col("status", "select", { options: ["active", "inactive"] });
        expect(parseFilterValue(select, "eq", "active")).toEqual({ ok: true, value: "active" });
        expect(parseFilterValue(select, "eq", "unknown").ok).toBe(false);
    });

    it("текст обрезает пробелы и не принимает пустое или слишком длинное", () => {
        expect(parseFilterValue(col("name"), "contains", "  роутер ")).toEqual({ ok: true, value: "роутер" });
        expect(parseFilterValue(col("name"), "contains", "   ").ok).toBe(false);
        expect(parseFilterValue(col("name"), "contains", "x".repeat(201)).ok).toBe(false);
    });

    it("«одно из»: строка через запятую или массив, каждое значение проверяется по типу", () => {
        expect(parseFilterValue(col("n", "number"), "in", "1, 2 ,3")).toEqual({ ok: true, value: [1, 2, 3] });
        expect(parseFilterValue(col("n", "number"), "in", "1, x").ok).toBe(false);
        expect(parseFilterValue(col("n", "number"), "in", " , ").ok).toBe(false);
        const select = col("status", "select", { options: ["a", "b"] });
        expect(parseFilterValue(select, "in", ["a", "b"])).toEqual({ ok: true, value: ["a", "b"] });
        expect(parseFilterValue(select, "in", ["a", "z"]).ok).toBe(false);
        expect(parseFilterValue(col("n", "number"), "in", Array.from({ length: 101 }, (_, i) => i)).ok).toBe(false);
    });
});

describe("фильтры: подписи и список операций", () => {
    const columns = [col("amount", "number", { label: "Сумма" }), col("closed_at", "date", { label: "Закрыта" }), col("owner", "text", { label: "Менеджер" })];

    it("чип читается как фраза", () => {
        expect(describeFilter({ field: "amount", op: "gte", value: 100 }, columns)).toBe("Сумма не меньше 100");
        expect(describeFilter({ field: "closed_at", op: "gte", value: "2026-11-01" }, columns)).toBe("Закрыта с 01.11.2026");
        expect(describeFilter({ field: "owner", op: "is_null" }, columns)).toBe("Менеджер пусто");
        expect(describeFilter({ field: "owner", op: "in", value: ["Иванов", "Петров"] }, columns)).toBe("Менеджер одно из Иванов, Петров");
    });

    it("колонка, которой уже нет в источнике, показывается по ключу", () => {
        expect(describeFilter({ field: "cf_9", op: "eq", value: "x" }, columns)).toBe("cf_9 равно x");
    });

    it("подписи операций для дат отличаются", () => {
        expect(opLabel("gt", "number")).toBe("больше");
        expect(opLabel("gt", "date")).toBe("позже");
        expect(opLabel("lt", "datetime")).toBe("раньше");
        expect(opLabel("contains", "text")).toBe("содержит");
    });

    it("по времени «равно» не предлагается, по дате — предлагается", () => {
        expect(opsFor({ type: "datetime", ops: ["eq", "gt", "lt"] })).toEqual(["gt", "lt"]);
        expect(opsFor({ type: "date", ops: ["eq", "gt"] })).toEqual(["eq", "gt"]);
        expect(opsFor({ type: "text" })).toEqual([]);
    });

    it("фильтровать можно только по колонкам с операциями", () => {
        const all = [col("a"), { ...col("b"), filterable: false }, { ...col("c"), ops: [] }];
        expect(filterableColumns(all).map(c => c.key)).toEqual(["a"]);
    });
});

describe("выбор и порядок колонок", () => {
    const meta = {
        columns: ["id", "name", "phone", "owner_name", "notes"].map(k => col(k)),
        default_columns: ["name", "phone", "owner_name"],
    };

    it("без сохранённого выбора — набор источника по умолчанию", () => {
        expect(visibleColumnKeys(meta, null)).toEqual(["name", "phone", "owner_name"]);
    });

    it("сохранённый выбор сохраняет порядок и отбрасывает исчезнувшие колонки и повторы", () => {
        expect(visibleColumnKeys(meta, ["phone", "name", "cf_gone", "phone"])).toEqual(["phone", "name"]);
    });

    it("если ничего не осталось — по умолчанию, а если и его нет — первые колонки", () => {
        expect(visibleColumnKeys(meta, ["cf_gone"])).toEqual(["name", "phone", "owner_name"]);
        const bare = { columns: Array.from({ length: 9 }, (_, i) => col(`c${i}`)), default_columns: [] };
        expect(visibleColumnKeys(bare, null)).toEqual(["c0", "c1", "c2", "c3", "c4", "c5"]);
    });

    it("columnsByKeys отдаёт объекты в нужном порядке", () => {
        expect(columnsByKeys(meta, ["phone", "name"]).map(c => c.key)).toEqual(["phone", "name"]);
    });

    it("скрыть и показать колонку; последнюю видимую скрыть нельзя", () => {
        expect(toggleColumn(["a", "b"], "a")).toEqual(["b"]);
        expect(toggleColumn(["b"], "b")).toEqual(["b"]);
        expect(toggleColumn(["a"], "z")).toEqual(["a", "z"]);
    });

    it("сдвиг колонки не выходит за края и не меняет исходный массив", () => {
        const keys = ["a", "b", "c"];
        expect(moveColumn(keys, "b", -1)).toEqual(["b", "a", "c"]);
        expect(moveColumn(keys, "b", 1)).toEqual(["a", "c", "b"]);
        expect(moveColumn(keys, "a", -1)).toEqual(keys);
        expect(moveColumn(keys, "c", 1)).toEqual(keys);
        expect(moveColumn(keys, "zzz", 1)).toEqual(keys);
        expect(keys).toEqual(["a", "b", "c"]);
    });
});

describe("хранилище настроек", () => {
    it("запоминает выбор колонок по источникам", () => {
        const storage = fakeStorage();
        saveColumnPrefs("clients", ["name", "phone"], storage);
        saveColumnPrefs("uct_5", ["c1"], storage);
        expect(loadColumnPrefs("clients", storage)).toEqual(["name", "phone"]);
        expect(loadColumnPrefs("uct_5", storage)).toEqual(["c1"]);
        expect(loadColumnPrefs("deals", storage)).toBeNull();
        saveColumnPrefs("clients", null, storage); // «по умолчанию» стирает запись
        expect(loadColumnPrefs("clients", storage)).toBeNull();
    });

    it("испорченное значение не ломает загрузку", () => {
        expect(loadColumnPrefs("clients", fakeStorage({ spisoc_tables_cols_clients: "{не json" }))).toBeNull();
        expect(loadColumnPrefs("clients", fakeStorage({ spisoc_tables_cols_clients: "{\"a\":1}" }))).toBeNull();
        expect(loadColumnPrefs("clients", fakeStorage({ spisoc_tables_cols_clients: "[\"a\", 5, \"b\"]" }))).toEqual(["a", "b"]);
    });

    it("недоступное хранилище не роняет страницу", () => {
        const broken = { getItem: () => { throw new Error("denied"); }, setItem: () => { throw new Error("denied"); }, removeItem: () => { throw new Error("denied"); } };
        expect(loadColumnPrefs("clients", broken)).toBeNull();
        expect(() => saveColumnPrefs("clients", ["a"], broken)).not.toThrow();
        expect(loadLastSource(broken)).toBeNull();
        expect(() => saveLastSource("clients", broken)).not.toThrow();
        expect(loadColumnPrefs("clients", null)).toBeNull();
    });

    it("запоминает последнюю открытую таблицу", () => {
        const storage = fakeStorage();
        expect(loadLastSource(storage)).toBeNull();
        saveLastSource("uct_7", storage);
        expect(loadLastSource(storage)).toBe("uct_7");
    });
});
