import { describe, expect, it, vi } from "vitest";
import { addEvent, createEventBus, emptyBatch, mergeRows, needsSourcesReload, planRefresh, pruneToMeta } from "./liveSync";

const event = (extra = {}) => ({ source: "deals", ids: [], reload: false, meta: false, sources: false, ...extra });
const row = (id, version, extra = {}) => ({ _id: id, _version: version, ...extra });

describe("createEventBus", () => {
    it("раздаёт событие всем подписчикам и отписывает", () => {
        const bus = createEventBus();
        const a = vi.fn();
        const b = vi.fn();
        const offA = bus.subscribe(a);
        bus.subscribe(b);
        bus.emit({ x: 1 });
        offA();
        bus.emit({ x: 2 });
        expect(a.mock.calls).toEqual([[{ x: 1 }]]);
        expect(b.mock.calls).toEqual([[{ x: 1 }], [{ x: 2 }]]);
    });

    it("сбой одного подписчика не мешает остальным", () => {
        const bus = createEventBus();
        const ok = vi.fn();
        bus.subscribe(() => { throw new Error("boom"); });
        bus.subscribe(ok);
        bus.emit({});
        expect(ok).toHaveBeenCalledOnce();
    });
});

describe("addEvent / planRefresh", () => {
    it("склеивает ids нескольких событий об одной таблице", () => {
        let batch = emptyBatch();
        batch = addEvent(batch, event({ ids: [1, 2] }), "deals");
        batch = addEvent(batch, event({ ids: [2, 3] }), "deals");
        expect([...batch.ids].sort()).toEqual([1, 2, 3]);
        expect(planRefresh(batch)).toEqual({ sources: false, meta: false, rows: true, force: false });
    });

    it("не трогает прошлую пачку (новый объект)", () => {
        const first = emptyBatch();
        const second = addEvent(first, event({ ids: [1] }), "deals");
        expect(first.ids.size).toBe(0);
        expect(second).not.toBe(first);
    });

    it("пропускает события про другие таблицы", () => {
        const batch = addEvent(emptyBatch(), event({ source: "clients", ids: [5] }), "deals");
        expect(batch.touched).toBe(false);
        expect(planRefresh(batch)).toEqual({ sources: false, meta: false, rows: false, force: false });
    });

    it("reload требует замены страницы целиком", () => {
        const batch = addEvent(addEvent(emptyBatch(), event({ ids: [1] }), "deals"), event({ reload: true }), "deals");
        expect(planRefresh(batch)).toMatchObject({ rows: true, force: true });
    });

    it("meta заменяет обновление строк: строки придут вместе с новыми колонками", () => {
        const batch = addEvent(addEvent(emptyBatch(), event({ ids: [1] }), "deals"), event({ meta: true }), "deals");
        expect(planRefresh(batch)).toMatchObject({ meta: true, rows: false });
    });

    it("событие про список таблиц не касается открытой таблицы", () => {
        const batch = addEvent(emptyBatch(), { source: null, ids: [], reload: false, meta: false, sources: true }, "deals");
        expect(batch.touched).toBe(false);
        expect(planRefresh(batch).sources).toBe(true);
    });

    it("переподключение сокета перечитывает всё", () => {
        const batch = addEvent(emptyBatch(), { reconnected: true }, "deals");
        expect(planRefresh(batch)).toEqual({ sources: true, meta: true, rows: false, force: true });
    });

    it("пустое событие игнорируется", () => {
        const batch = emptyBatch();
        expect(addEvent(batch, null, "deals")).toBe(batch);
    });

    it("пустая пачка ничего не обновляет", () => {
        expect(planRefresh(emptyBatch())).toEqual({ sources: false, meta: false, rows: false, force: false });
    });
});

describe("needsSourcesReload", () => {
    it("да для sources и переподключения, нет для остальных", () => {
        expect(needsSourcesReload({ sources: true })).toBe(true);
        expect(needsSourcesReload({ reconnected: true })).toBe(true);
        expect(needsSourcesReload(event({ ids: [1] }))).toBe(false);
        expect(needsSourcesReload(null)).toBe(false);
    });
});

describe("mergeRows", () => {
    it("строка с той же версией остаётся прежним объектом (эхо своей правки)", () => {
        const local = [row(1, "v2", { name: "Моя правка" })];
        const merged = mergeRows(local, [row(1, "v2", { name: "Моя правка" })]);
        expect(merged.changed).toBe(false);
        expect(merged.items[0]).toBe(local[0]);
        expect(merged.replacedIds).toEqual([]);
    });

    it("строка с новой версией берётся с сервера", () => {
        const local = [row(1, "v1", { name: "Старое" }), row(2, "v1", { name: "Б" })];
        const fresh = [row(1, "v2", { name: "Чужая правка" }), row(2, "v1", { name: "Б" })];
        const merged = mergeRows(local, fresh);
        expect(merged.changed).toBe(true);
        expect(merged.items[0]).toBe(fresh[0]);
        expect(merged.items[1]).toBe(local[1]);
        expect(merged.replacedIds).toEqual([1]);
    });

    it("строка с несохранёнными правками не подменяется", () => {
        const local = [row(1, "v1", { name: "Печатаю" })];
        const merged = mergeRows(local, [row(1, "v2", { name: "Чужая правка" })], { isPending: id => id === 1 });
        expect(merged.items[0]).toBe(local[0]);
        expect(merged.changed).toBe(false);
    });

    it("свежая версия из очереди правок считается своей", () => {
        const local = [row(1, "v1", { name: "А" })];
        const versionOf = r => (r._id === 1 ? "v2" : r._version);
        expect(mergeRows(local, [row(1, "v2", { name: "А" })], { versionOf }).changed).toBe(false);
    });

    it("force заменяет даже строки с той же версией (связанные колонки)", () => {
        const local = [row(1, "v1", { client_name: "Старое имя" })];
        const fresh = [row(1, "v1", { client_name: "Новое имя" })];
        const merged = mergeRows(local, fresh, { force: true });
        expect(merged.items[0]).toBe(fresh[0]);
        expect(merged.changed).toBe(true);
    });

    it("force не трогает строку с несохранёнными правками", () => {
        const local = [row(1, "v1", { name: "Печатаю" })];
        const merged = mergeRows(local, [row(1, "v1", { name: "С сервера" })], { force: true, isPending: () => true });
        expect(merged.items[0]).toBe(local[0]);
    });

    it("появление, исчезновение и перестановка строк — как на сервере", () => {
        const local = [row(1, "v1"), row(2, "v1"), row(3, "v1")];
        const fresh = [row(3, "v1"), row(4, "v1"), row(1, "v1")];
        const merged = mergeRows(local, fresh);
        expect(merged.items.map(r => r._id)).toEqual([3, 4, 1]);
        expect(merged.changed).toBe(true);
        expect(merged.replacedIds).toEqual([4]);
    });

    it("одинаковый состав и версии — без изменений", () => {
        const local = [row(1, "v1"), row(2, "v1")];
        expect(mergeRows(local, [row(1, "v1"), row(2, "v1")]).changed).toBe(false);
    });
});

describe("pruneToMeta", () => {
    const meta = { columns: [{ key: "a" }, { key: "b" }] };

    it("убирает колонки, фильтры и сортировку по исчезнувшим полям", () => {
        const result = pruneToMeta(
            meta,
            { keys: ["a", "gone", "b"], filters: [{ field: "gone", op: "eq", value: 1 }, { field: "a", op: "eq", value: 2 }], sort: [{ field: "gone", direction: "asc" }] },
            ["a"],
        );
        expect(result.keys).toEqual(["a", "b"]);
        expect(result.filters).toEqual([{ field: "a", op: "eq", value: 2 }]);
        expect(result.sort).toEqual([]);
        expect(result).toMatchObject({ keysChanged: true, filtersChanged: true, sortChanged: true });
    });

    it("если колонок не осталось — берёт запасной набор", () => {
        const result = pruneToMeta(meta, { keys: ["gone"], filters: [], sort: [] }, ["a", "b"]);
        expect(result.keys).toEqual(["a", "b"]);
    });

    it("ничего не меняет, когда всё на месте", () => {
        const result = pruneToMeta(meta, { keys: ["b", "a"], filters: [], sort: [] }, ["a"]);
        expect(result).toMatchObject({ keys: ["b", "a"], keysChanged: false, filtersChanged: false, sortChanged: false });
    });
});
