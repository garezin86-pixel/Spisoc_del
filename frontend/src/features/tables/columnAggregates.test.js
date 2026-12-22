import { describe, expect, it } from "vitest";
import { aggregateFor, loadColumnAggregates, saveColumnAggregates, withColumnAggregate } from "./columnAggregates";

const fakeStorage = () => { const m = new Map(); return { getItem: k => m.get(k) ?? null, setItem: (k, v) => m.set(k, v), removeItem: k => m.delete(k), m }; };

describe("итог по колонкам", () => {
    it("у колонки своя функция, у остальных общая", () => {
        const aggs = { amount: "max" };
        expect(aggregateFor(aggs, "amount", "sum")).toBe("max");
        expect(aggregateFor(aggs, "price", "sum")).toBe("sum");
        expect(aggregateFor({ amount: "мусор" }, "amount", "avg")).toBe("avg");
        expect(aggregateFor(undefined, "amount", "sum")).toBe("sum");
    });
    it("выбор общей функции или null снимает запись о колонке", () => {
        expect(withColumnAggregate({}, "a", "max", "sum")).toEqual({ a: "max" });
        expect(withColumnAggregate({ a: "max" }, "a", "sum", "sum")).toEqual({});
        expect(withColumnAggregate({ a: "max", b: "min" }, "a", null, "sum")).toEqual({ b: "min" });
        expect(withColumnAggregate({}, "a", "нет такой", "sum")).toEqual({});
    });
    it("сохраняется по источнику, пустой набор стирает запись", () => {
        const s = fakeStorage();
        saveColumnAggregates("deals", { amount: "avg" }, s);
        expect(loadColumnAggregates("deals", s)).toEqual({ amount: "avg" });
        expect(loadColumnAggregates("clients", s)).toEqual({});
        saveColumnAggregates("deals", {}, s);
        expect(s.m.size).toBe(0);
    });
    it("испорченные данные и запрещённое хранилище не ломают таблицу", () => {
        const s = fakeStorage();
        s.setItem("spisoc_tables_aggs:a", "{нет");
        expect(loadColumnAggregates("a", s)).toEqual({});
        s.setItem("spisoc_tables_aggs:b", JSON.stringify({ x: "sum", y: "drop table", z: 5 }));
        expect(loadColumnAggregates("b", s)).toEqual({ x: "sum" });
        s.setItem("spisoc_tables_aggs:c", JSON.stringify([1, 2]));
        expect(loadColumnAggregates("c", s)).toEqual({});
        const broken = { getItem() { throw new Error("запрещено"); }, setItem() { throw new Error("запрещено"); }, removeItem() {} };
        expect(loadColumnAggregates("a", broken)).toEqual({});
        expect(() => saveColumnAggregates("a", { x: "sum" }, broken)).not.toThrow();
    });
});
