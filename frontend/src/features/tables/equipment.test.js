import { describe, expect, it } from "vitest";
import { itemPatch, itemsAccess, itemsTotal, newItemPayload, parseItemName, parsePrice, priceDraft } from "./equipment";

describe("parsePrice", () => {
    it("понимает запятую, пробелы и пусто", () => {
        expect(parsePrice("1 234,50")).toEqual({ ok: true, value: 1234.5 });
        expect(parsePrice("120.5")).toEqual({ ok: true, value: 120.5 });
        expect(parsePrice("0")).toEqual({ ok: true, value: 0 });
        expect(parsePrice("  ")).toEqual({ ok: true, value: null });
        expect(parsePrice(null)).toEqual({ ok: true, value: null });
    });
    it("отрицательное, не число, три знака, слишком большое", () => {
        expect(parsePrice("-5").ok).toBe(false);
        expect(parsePrice("abc").ok).toBe(false);
        expect(parsePrice("1,2,3").ok).toBe(false);
        expect(parsePrice("1,234").error).toMatch(/двух знаков/);
        expect(parsePrice("1".repeat(13)).error).toMatch(/слишком большая/);
        expect(parsePrice("9".repeat(12)).ok).toBe(true);
    });
});

describe("parseItemName / newItemPayload", () => {
    it("обрезает пробелы, пустое и длинное — ошибка", () => {
        expect(parseItemName("  Роутер X  ")).toEqual({ ok: true, value: "Роутер X" });
        expect(parseItemName("   ").ok).toBe(false);
        expect(parseItemName("я".repeat(201)).error).toMatch(/200/);
        expect(parseItemName("я".repeat(200)).ok).toBe(true);
    });
    it("новая позиция: название обязательно, цена по желанию", () => {
        expect(newItemPayload({ name: "ONU", priceText: "" })).toEqual({ ok: true, value: { name: "ONU", price: null } });
        expect(newItemPayload({ name: "ONU", priceText: "99,9" })).toEqual({ ok: true, value: { name: "ONU", price: 99.9 } });
        expect(newItemPayload({ name: "", priceText: "1" }).ok).toBe(false);
        expect(newItemPayload({ name: "ONU", priceText: "x" }).ok).toBe(false);
    });
});

describe("itemPatch", () => {
    const item = { id: 1, name: "ONU", price: 100 };
    it("только изменённое", () => {
        expect(itemPatch(item, { name: "ONU", priceText: "100" })).toEqual({ ok: true, value: {} });
        expect(itemPatch(item, { name: "ONU-2", priceText: "100,00" })).toEqual({ ok: true, value: { name: "ONU-2" } });
        expect(itemPatch(item, { name: "ONU", priceText: "150" })).toEqual({ ok: true, value: { price: 150 } });
    });
    it("пустая цена очищает её, у позиции без цены пустое поле — не изменение", () => {
        expect(itemPatch(item, { name: "ONU", priceText: "" })).toEqual({ ok: true, value: { price: null } });
        expect(itemPatch({ id: 2, name: "A", price: null }, { name: "A", priceText: "" })).toEqual({ ok: true, value: {} });
    });
    it("ошибки названия и цены", () => {
        expect(itemPatch(item, { name: " ", priceText: "1" }).ok).toBe(false);
        expect(itemPatch(item, { name: "ONU", priceText: "-1" }).ok).toBe(false);
    });
});

describe("priceDraft", () => {
    it("число с запятой, пусто — пустая строка", () => {
        expect(priceDraft(1234.5)).toBe("1234,5");
        expect(priceDraft(null)).toBe("");
        expect(priceDraft(undefined)).toBe("");
    });
});

describe("itemsAccess", () => {
    const open = { owner_id: 5, closed_at: null };
    const closed = { owner_id: 5, closed_at: "2026-11-21T10:00:00Z" };
    it("ответственный правит открытую сделку", () => {
        expect(itemsAccess({ deal: open, currentUserId: 5 }).allowed).toBe(true);
    });
    it("ответственный не правит закрытую", () => {
        const r = itemsAccess({ deal: closed, currentUserId: 5 });
        expect(r.allowed).toBe(false);
        expect(r.reason).toMatch(/закрыта/);
    });
    it("manager и admin правят и закрытую", () => {
        expect(itemsAccess({ deal: closed, canManage: true, currentUserId: 1 }).allowed).toBe(true);
    });
    it("чужую сделку обычный пользователь не правит; сделка без ответственного — тоже", () => {
        expect(itemsAccess({ deal: open, currentUserId: 6 }).allowed).toBe(false);
        expect(itemsAccess({ deal: { owner_id: null, closed_at: null }, currentUserId: null }).allowed).toBe(false);
    });
});

describe("itemsTotal", () => {
    it("считает без ошибок округления, позиции без цены не входят", () => {
        expect(itemsTotal([{ price: 0.1 }, { price: 0.2 }, { price: null }, { price: 10 }])).toEqual({ amount: 10.3, priced: 3 });
    });
    it("пусто", () => {
        expect(itemsTotal([])).toEqual({ amount: 0, priced: 0 });
    });
});
