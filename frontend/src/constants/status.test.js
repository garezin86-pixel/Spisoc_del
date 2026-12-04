import { describe, expect, it } from "vitest";
import { isTaskDone, taskStats } from "./status";

describe("isTaskDone", () => {
    it("готовность определяет только статус", () => {
        expect(isTaskDone({ status: "done" })).toBe(true);
        for (const status of ["backlog", "todo", "in_progress", "review"]) expect(isTaskDone({ status })).toBe(false);
    });
    it("поле is_done у задачи не учитывается: его нет в ответе API", () => {
        expect(isTaskDone({ status: "todo", is_done: true })).toBe(false);
        expect(isTaskDone({ status: "done", is_done: false })).toBe(true);
        expect(isTaskDone({ is_done: true })).toBe(false);
    });
    it("пустая задача не готова", () => {
        expect(isTaskDone(null)).toBe(false);
        expect(isTaskDone(undefined)).toBe(false);
        expect(isTaskDone({})).toBe(false);
    });
});

describe("taskStats", () => {
    it("считает готовые по статусу, как приходит из API после загрузки", () => {
        const tasks = [{ status: "done" }, { status: "done" }, { status: "todo" }, { status: "review" }];
        expect(taskStats(tasks)).toEqual({ total: 4, done: 2, pending: 2, percent: 50 });
    });
    it("пустой список — нули, процент округляется", () => {
        expect(taskStats([])).toEqual({ total: 0, done: 0, pending: 0, percent: 0 });
        expect(taskStats([{ status: "done" }, { status: "todo" }, { status: "todo" }]).percent).toBe(33);
    });
});
