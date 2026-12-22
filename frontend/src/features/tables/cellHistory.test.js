import { describe, expect, it } from "vitest";
import { actorName, changeVerb, describeChange, displayValue, formatWhen } from "./cellHistory";

const text = { key: "name", label: "Название", type: "text" };
const number = { key: "amount", label: "Сумма", type: "number" };
const date = { key: "due", label: "Срок", type: "date" };
const bool = { key: "done", label: "Готово", type: "boolean" };
const client = { key: "client", label: "Клиент", type: "client" };

describe("история ячейки: подписи", () => {
    it("задано, очищено, изменено", () => {
        expect(changeVerb({ old: null, new: "a" })).toBe("Задано");
        expect(changeVerb({ old: "", new: "a" })).toBe("Задано");
        expect(changeVerb({ old: "a", new: null })).toBe("Очищено");
        expect(changeVerb({ old: "a", new: "b" })).toBe("Изменено");
        expect(changeVerb({ old: 0, new: 5 })).toBe("Изменено"); // ноль — это значение, а не пусто
        expect(changeVerb({ old: false, new: true })).toBe("Изменено");
    });
    it("значения показываются по типу колонки", () => {
        expect(displayValue(1500.5, null, number).replace(/\s/g, " ")).toBe("1 500,5"); // разряды разделены неразрывным пробелом
        expect(displayValue("2026-12-18", null, date)).toBe("18.12.2026");
        expect(displayValue(true, null, bool)).toBe("Да");
        expect(displayValue(false, null, bool)).toBe("Нет"); // false — не «пусто»
        expect(displayValue(null, null, text)).toBe("—");
        expect(displayValue("", null, text)).toBe("—");
    });
    it("у связей вместо номера название, а без названия — номер", () => {
        expect(displayValue(7, "Ромашка", client)).toBe("Ромашка");
        expect(displayValue(7, null, client)).toBe("#7");
        expect(displayValue(null, null, client)).toBe("—");
    });
    it("describeChange собирает глагол и обе стороны", () => {
        expect(describeChange({ old: "А", new: "Б" }, text)).toEqual({ verb: "Изменено", from: "А", to: "Б" });
        expect(describeChange({ old: 100, new: null }, number)).toEqual({ verb: "Очищено", from: "100", to: "—" });
        expect(describeChange({ old: null, new: 7, new_label: "Ромашка" }, client)).toEqual({ verb: "Задано", from: "—", to: "Ромашка" });
    });
    it("время и автор", () => {
        expect(formatWhen("2026-12-18T14:05:00Z")).toMatch(/2026/);
        expect(formatWhen(null)).toBe("");
        expect(formatWhen("не дата")).toBe("");
        expect(actorName({ user_name: "Иван" })).toBe("Иван");
        expect(actorName({ user_name: null })).toBe("система");
    });
});
