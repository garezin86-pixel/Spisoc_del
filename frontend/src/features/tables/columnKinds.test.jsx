import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { cellDraft, editorKind, parseCellInput, sameValue } from "./cellEdit";
import { linkHref } from "./columnKinds";
import { ConvertType } from "./ConvertType";
import { formatCell, opLabel } from "./tableLogic";
import { FILE_COLUMN_TYPES, columnsPayload, newColumnDraft, rulesDraft, rulesPatch } from "./userTables";

const money = { type: "number", format: "money", currency: "USD", editable: true };
const multi = { type: "multiselect", options: ["A", "B"], editable: true };

describe("новые типы", () => {
    it("ссылки только безопасные", () => {
        expect(linkHref("https://a.ua", "url")).toBe("https://a.ua");
        expect(linkHref("javascript:alert(1)", "url")).toBeNull();
        expect(linkHref("a@b.ua", "email")).toBe("mailto:a@b.ua");
        expect(linkHref("a@b.ua?bcc=x@y.z", "email")).toBeNull();
        expect(linkHref("+38 (050) 1-2", "phone")).toBe("tel:+3805012");
    });
    it("деньги и процент показываются с единицей и вводятся с ней", () => {
        expect(formatCell(5, money)).toContain("USD");
        expect(formatCell(15, { type: "number", format: "percent" })).toBe("15 %");
        expect(parseCellInput(money, "1 200,5 $").value).toBe(1200.5);
    });
    it("множественный выбор", () => {
        expect(editorKind(multi)).toBe("multiselect");
        expect(cellDraft(null, multi)).toEqual([]);
        expect(parseCellInput(multi, "B, A").value).toEqual(["A", "B"]);
        expect(parseCellInput(multi, "C").ok).toBe(false);
        expect(sameValue([], null)).toBe(true);
        expect(sameValue(["A"], ["A"])).toBe(true);
        expect(opLabel("in", "multiselect")).toBe("содержит любое из");
        expect(editorKind({ type: "text", format: "long_text" })).toBe("textarea");
    });
    it("настройки колонок", () => {
        expect(columnsPayload([newColumnDraft({ name: "Ц", data_type: "money" })])[0].currency).toBe("UAH");
        expect(FILE_COLUMN_TYPES.map(t => t.value)).not.toContain("money");
        const column = { data_type: "long_text" };
        expect(rulesPatch(column, { ...rulesDraft(column), maxLength: "5000" }).patch.max_length).toBe(5000);
    });
    it("смена типа не предлагается связям и формулам", () => {
        expect(renderToStaticMarkup(<ConvertType column={{ name: "x", data_type: "client" }} />)).toBe("");
        expect(renderToStaticMarkup(<ConvertType column={{ name: "x", data_type: "text" }} />)).toContain("сменить тип");
    });
});
