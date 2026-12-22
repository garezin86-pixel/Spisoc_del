import { describe, expect, it } from "vitest";
import {
    HISTORY_LIMIT, canRedo, canUndo, cellsPayload, commit, describeEntry, emptyHistory, fillsAfter, fillsPayload, pasteEntry, peek, record,
} from "./history";

const edit = (rowId, before, after, field = "name") => ({ kind: "cells", label: "правка ячейки", changes: [{ rowId, field, before, after }] });

describe("история: стеки", () => {
    it("пустая история ничего не отменяет и не повторяет", () => {
        const h = emptyHistory();
        expect([canUndo(h), canRedo(h), peek(h, "undo"), peek(h, "redo")]).toEqual([false, false, null, null]);
        expect(commit(h, "undo")).toBe(h);
    });
    it("отмена переносит запись в «повторить», повтор возвращает обратно", () => {
        let h = record(emptyHistory(), edit(1, "a", "b"));
        h = record(h, edit(2, "x", "y"));
        expect(h.past).toHaveLength(2);
        h = commit(h, "undo");
        expect([h.past.length, h.future.length]).toEqual([1, 1]);
        expect(peek(h, "redo").changes[0].rowId).toBe(2);
        h = commit(h, "redo");
        expect([h.past.length, h.future.length]).toEqual([2, 0]);
    });
    it("новое действие после отмены стирает «повторить»", () => {
        let h = record(emptyHistory(), edit(1, "a", "b"));
        h = commit(h, "undo");
        expect(canRedo(h)).toBe(true);
        h = record(h, edit(3, "p", "q"));
        expect(canRedo(h)).toBe(false);
    });
    it("правка без изменения значения в историю не попадает", () => {
        expect(record(emptyHistory(), edit(1, "a", "a")).past).toEqual([]);
        expect(record(emptyHistory(), edit(1, null, undefined)).past).toEqual([]);
        expect(record(emptyHistory(), { kind: "cells", label: "x", changes: [] }).past).toEqual([]);
    });
    it("хранится не больше HISTORY_LIMIT действий: старые забываются", () => {
        let h = emptyHistory();
        for (let i = 0; i < HISTORY_LIMIT + 20; i += 1) h = record(h, edit(i, "a", "b"));
        expect(h.past).toHaveLength(HISTORY_LIMIT);
        expect(h.past[0].changes[0].rowId).toBe(20);
    });
});

describe("история: запросы отмены и повтора", () => {
    const paste = { kind: "cells", label: "вставка", changes: [
        { rowId: 1, field: "name", before: "A", after: "B" }, { rowId: 1, field: "amount", before: 5, after: 9 },
        { rowId: 2, field: "name", before: null, after: "C" },
    ] };
    it("отмена пишет прежние значения, группируя ячейки по строкам, и несёт известную версию строки", () => {
        const rows = cellsPayload(paste, "undo", id => (id === 1 ? "v1" : null));
        expect(rows).toEqual([
            { row_id: 1, version: "v1", values: { name: "A", amount: 5 } },
            { row_id: 2, version: null, values: { name: null } },
        ]);
    });
    it("повтор пишет новые значения", () => {
        expect(cellsPayload(paste, "redo")[0].values).toEqual({ name: "B", amount: 9 });
    });
    it("пустое прежнее значение уходит как null, а не как undefined", () => {
        const rows = cellsPayload({ changes: [{ rowId: 7, field: "note", before: undefined, after: "x" }] }, "undo");
        expect(rows[0].values.note).toBeNull();
    });
});

describe("история: заливка", () => {
    const entry = { kind: "fills", label: "заливка", changes: [
        { rowId: 1, field: "name", before: null, after: "red" }, { rowId: 2, field: "name", before: "blue", after: "green" },
    ] };
    it("отмена возвращает прежние цвета, null снимает заливку", () => {
        expect(fillsPayload(entry, "undo")).toEqual([
            { row_id: 1, field: "name", color: null }, { row_id: 2, field: "name", color: "blue" },
        ]);
    });
    it("на экране заливка меняется без перечитывания и не трогает чужие ячейки", () => {
        const fills = { 1: { name: "red", amount: "gray" }, 2: { name: "green" } };
        const undone = fillsAfter(fills, entry, "undo");
        expect(undone).toEqual({ 1: { amount: "gray" }, 2: { name: "blue" } });
        expect(fillsAfter(undone, entry, "redo")).toEqual(fills);
        expect(fills[1].name).toBe("red"); // исходный объект не изменён
    });
});

describe("история: вставка", () => {
    it("прежние значения берутся из строк на экране, а описание считает ячейки", () => {
        const plan = { rows: [{ row_id: 1, version: "v", values: { name: "Новое", amount: 10 } }, { row_id: 9, version: null, values: { name: "Z" } }] };
        const items = [{ _id: 1, name: "Старое", amount: 3 }];
        const entry = pasteEntry(plan, items);
        expect(entry.changes).toEqual([
            { rowId: 1, field: "name", before: "Старое", after: "Новое" },
            { rowId: 1, field: "amount", before: 3, after: 10 },
            { rowId: 9, field: "name", before: null, after: "Z" },
        ]);
        expect(describeEntry(entry)).toBe("вставка (ячеек: 3)");
        expect(describeEntry(edit(1, "a", "b"))).toBe("правка ячейки");
        expect(describeEntry(null)).toBe("");
    });
});
