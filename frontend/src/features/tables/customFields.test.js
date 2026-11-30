import { describe, expect, it } from "vitest";
import { MAX_FIELDS, entityForSource, fieldAsColumn, fieldPayload, fieldsLeft, validateNewFields } from "./customFields";
import { newColumnDraft } from "./userTables";

const field = (id, name, field_type = "text", extra = {}) => ({ id, name, field_type, options: null, position: id, ...extra });
const draft = (name, data_type = "text", extra = {}) => newColumnDraft({ name, data_type, ...extra });

describe("entityForSource", () => {
    it("клиенты — поля клиента, сделки и оборудование — поля сделки, остальное — нет", () => {
        expect(entityForSource("clients")).toBe("client");
        expect(entityForSource("deals")).toBe("deal");
        expect(entityForSource("deal_items")).toBe("deal");
        expect(entityForSource("uct_5")).toBeNull();
    });
});

describe("validateNewFields", () => {
    it("пусто", () => {
        expect(validateNewFields([], [draft("")])).toMatch(/Введите название/);
    });
    it("повтор существующего поля без учёта регистра и повтор среди новых", () => {
        expect(validateNewFields([field(1, "ЛС")], [draft("лс")])).toMatch(/повторяется/);
        expect(validateNewFields([], [draft("Тариф"), draft("тариф")])).toMatch(/повторяется/);
    });
    it("список без значений", () => {
        expect(validateNewFields([], [draft("Результат", "select")])).toMatch(/нет значений/);
        expect(validateNewFields([], [draft("Результат", "select", { optionsText: "Да, Нет" })])).toBeNull();
    });
    it("лимит полей на сущность", () => {
        const existing = Array.from({ length: MAX_FIELDS }, (_, i) => field(i + 1, `П${i}`));
        expect(validateNewFields(existing, [draft("Ещё")])).toMatch(/Не больше 30/);
        expect(validateNewFields(existing.slice(1), [draft("Ещё")])).toBeNull();
    });
    it("пустые черновики среди заполненных игнорируются", () => {
        expect(validateNewFields([], [draft("ЛС"), draft("")])).toBeNull();
    });
});

describe("fieldPayload / fieldAsColumn / fieldsLeft", () => {
    it("тело создания: options только у списка", () => {
        expect(fieldPayload("deal", draft(" ЛС "))).toEqual({ entity_type: "deal", name: "ЛС", field_type: "text" });
        expect(fieldPayload("client", draft("Статус", "select", { optionsText: "А\nБ" }))).toEqual({
            entity_type: "client", name: "Статус", field_type: "select", options: ["А", "Б"],
        });
    });
    it("поле как колонка: тип в data_type", () => {
        expect(fieldAsColumn(field(3, "Тариф", "number"))).toEqual({ id: 3, name: "Тариф", data_type: "number", options: null, position: 3 });
    });
    it("сколько осталось", () => {
        expect(fieldsLeft([])).toBe(30);
        expect(fieldsLeft(Array.from({ length: 31 }, (_, i) => field(i, `x${i}`)))).toBe(0);
    });
});
