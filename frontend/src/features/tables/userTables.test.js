import { describe, expect, it } from "vitest";
import {
    addableUsers, columnsPayload, draftsFromFile, fileSpecsPayload, initialMapping, lastPageAfterAdd, mappingPayload,
    membersPayload, moveColumnRequests, newColumnDraft, optionsText, parseOptions, reportCount, tableActions,
    usedFileColumn, validateColumns, validateFileSpecs, validateImportFile, validateMapping, validateTableName, COLUMN_TYPES, COLUMN_TYPES_WITH_FORMULA, FILE_COLUMN_TYPES, insertColumnRef, referencableColumns, typeLabel,
} from "./userTables";

const draft = (name, data_type = "text", extra = {}) => newColumnDraft({ name, data_type, ...extra });

describe("parseOptions", () => {
    it("делит по строкам, запятым и точкам с запятой, без пустых и повторов", () => {
        expect(parseOptions("Да\nНет, Возможно;да\n\n  ")).toEqual(["Да", "Нет", "Возможно"]);
    });
    it("пусто и null дают пустой список", () => {
        expect(parseOptions("")).toEqual([]);
        expect(parseOptions(null)).toEqual([]);
    });
    it("optionsText собирает обратно по строке на значение", () => {
        expect(optionsText(["А", "Б"])).toBe("А\nБ");
        expect(optionsText(null)).toBe("");
    });
});

describe("validateColumns / columnsPayload", () => {
    it("пустое название и повтор без учёта регистра", () => {
        expect(validateColumns([draft("")])).toMatch(/нет названия/);
        expect(validateColumns([draft("ЛС"), draft(" лс ")])).toMatch(/повторяется/);
    });
    it("у списка должны быть значения", () => {
        expect(validateColumns([draft("Статус", "select")])).toMatch(/нет значений/);
        expect(validateColumns([draft("Статус", "select", { optionsText: "Да, Нет" })])).toBeNull();
    });
    it("не больше 50 колонок", () => {
        const many = Array.from({ length: 51 }, (_, i) => draft(`К${i}`));
        expect(validateColumns(many)).toMatch(/не больше 50/);
        expect(validateColumns(many.slice(0, 50))).toBeNull();
    });
    it("пустой набор колонок допустим", () => {
        expect(validateColumns([])).toBeNull();
    });
    it("payload: options только у списков, названия без пробелов по краям", () => {
        expect(columnsPayload([draft(" ЛС ", "text", { optionsText: "лишнее" }), draft("Статус", "select", { optionsText: "А\nБ" })])).toEqual([
            { name: "ЛС", data_type: "text" },
            { name: "Статус", data_type: "select", options: ["А", "Б"] },
        ]);
    });
});

describe("validateTableName / validateImportFile", () => {
    it("название", () => {
        expect(validateTableName("   ")).toMatch(/Введите/);
        expect(validateTableName("x".repeat(101))).toMatch(/100/);
        expect(validateTableName(" Обзвон ")).toBeNull();
    });
    it("файл: тип, пустой, размер", () => {
        expect(validateImportFile(null)).toMatch(/Выберите/);
        expect(validateImportFile({ name: "a.pdf", size: 10 })).toMatch(/csv/);
        expect(validateImportFile({ name: "a.csv", size: 0 })).toMatch(/пустой/);
        expect(validateImportFile({ name: "a.xlsx", size: 6 * 1024 * 1024 })).toMatch(/5 МБ/);
        expect(validateImportFile({ name: "A.CSV", size: 100 })).toBeNull();
    });
});

describe("создание из файла", () => {
    const fileColumns = [
        { index: 0, header: "Имя", samples: ["Анна"], suggested_type: "text" },
        { index: 1, header: "Сумма", samples: ["12,5"], suggested_type: "number" },
        { index: 2, header: "Лишнее", samples: [], suggested_type: "text" },
    ];
    it("черновики: все выбраны, тип подсказан сервером", () => {
        const drafts = draftsFromFile(fileColumns);
        expect(drafts.map(d => [d.index, d.include, d.data_type])).toEqual([[0, true, "text"], [1, true, "number"], [2, true, "text"]]);
    });
    it("в запрос идут только выбранные, с названием и типом", () => {
        const drafts = draftsFromFile(fileColumns);
        drafts[2].include = false;
        drafts[1].name = " Итого ";
        expect(fileSpecsPayload(drafts)).toEqual([
            { index: 0, name: "Имя", data_type: "text" },
            { index: 1, name: "Итого", data_type: "number" },
        ]);
    });
    it("список из файла получает значения", () => {
        const drafts = draftsFromFile(fileColumns);
        drafts[0].data_type = "select";
        drafts[0].optionsText = "А, Б";
        expect(fileSpecsPayload(drafts)[0]).toEqual({ index: 0, name: "Имя", data_type: "select", options: ["А", "Б"] });
    });
    it("валидация: нужна хоть одна колонка, названия не повторяются среди выбранных", () => {
        const drafts = draftsFromFile(fileColumns);
        drafts.forEach(d => { d.include = false; });
        expect(validateFileSpecs(drafts)).toMatch(/хотя бы одну/);
        drafts[0].include = true;
        drafts[1].include = true;
        drafts[1].name = "имя";
        expect(validateFileSpecs(drafts)).toMatch(/повторяется/);
        drafts[2].name = "Другое";
        drafts[1].name = "Сумма";
        expect(validateFileSpecs(drafts)).toBeNull();
    });
});

describe("сопоставление при импорте", () => {
    it("подсказка сервера превращается в значения списков выбора", () => {
        expect(initialMapping({ c12: 0, c13: 2 })).toEqual({ c12: "0", c13: "2" });
        expect(initialMapping(null)).toEqual({});
    });
    it("в запрос идут числа, «не импортировать» отброшено", () => {
        expect(mappingPayload({ c12: "0", c13: "", c14: "3" })).toEqual({ c12: 0, c14: 3 });
    });
    it("валидация: пусто и дубликат колонки файла", () => {
        expect(validateMapping({ c12: "" })).toMatch(/хотя бы одну/);
        expect(validateMapping({ c12: "1", c13: "1" })).toMatch(/двух колонок/);
        expect(validateMapping({ c12: "1", c13: "0" })).toBeNull();
    });
    it("колонка файла, занятая другой колонкой таблицы", () => {
        const mapping = { c12: "0", c13: "1" };
        expect(usedFileColumn(mapping, "c13", 0)).toBe(true);
        expect(usedFileColumn(mapping, "c12", 0)).toBe(false);
    });
    it("число строк: при предпросмотре to_create, после импорта created", () => {
        expect(reportCount({ dry_run: true, to_create: 7, created: 0 })).toBe(7);
        expect(reportCount({ dry_run: false, to_create: 7, created: 6 })).toBe(6);
    });
});

describe("права и участники", () => {
    it("кнопки по флагам таблицы", () => {
        expect(tableActions({ can_edit_rows: true, can_manage: true })).toEqual({ addRow: true, importRows: true, deleteRows: true, settings: true });
        expect(tableActions({ can_edit_rows: false, can_manage: false })).toEqual({ addRow: false, importRows: false, deleteRows: false, settings: false });
    });
    it("не узнали права — править можно (проверит сервер), настройки скрыты", () => {
        expect(tableActions(null)).toMatchObject({ addRow: true, settings: false });
    });
    it("участники без повторов, can_edit по умолчанию true", () => {
        expect(membersPayload([{ user_id: 1 }, { user_id: 1, can_edit: false }, { user_id: 2, can_edit: false }])).toEqual([
            { user_id: 1, can_edit: true }, { user_id: 2, can_edit: false },
        ]);
    });
    it("кого можно добавить: не участники и не владелец", () => {
        const users = [{ id: 1 }, { id: 2 }, { id: 3 }];
        expect(addableUsers(users, [{ user_id: 2 }], 1).map(u => u.id)).toEqual([3]);
    });
});

describe("строки и порядок колонок", () => {
    it("страница новой строки", () => {
        expect(lastPageAfterAdd(0, 50)).toBe(1);
        expect(lastPageAfterAdd(49, 50)).toBe(1);
        expect(lastPageAfterAdd(50, 50)).toBe(2);
    });
    const cols = [{ id: 10, position: 0 }, { id: 11, position: 1 }, { id: 12, position: 2 }];
    it("сдвиг вниз меняет соседей", () => {
        expect(moveColumnRequests(cols, 10, 1)).toEqual([{ id: 11, position: 0 }, { id: 10, position: 1 }]);
    });
    it("края списка", () => {
        expect(moveColumnRequests(cols, 10, -1)).toBeNull();
        expect(moveColumnRequests(cols, 12, 1)).toBeNull();
        expect(moveColumnRequests(cols, 99, 1)).toBeNull();
    });
    it("дыры и совпадающие позиции после удалений нормализуются", () => {
        const gapped = [{ id: 1, position: 0 }, { id: 2, position: 5 }, { id: 3, position: 5 }];
        const requests = moveColumnRequests(gapped, 3, -1);
        const order = [...gapped].map(c => ({ ...c, position: requests.find(r => r.id === c.id)?.position ?? c.position }))
            .sort((a, b) => a.position - b.position).map(c => c.id);
        expect(order).toEqual([1, 3, 2]);
    });
});

describe("колонка-формула", () => {
    const formulaDraft = (extra = {}) => newColumnDraft({ name: "Сумма", data_type: "formula", formula: "{Цена} * {Количество}", ...extra });

    it("формула не входит в обычный выбор типов (создание таблицы, поля, импорт), но есть в настройках таблицы", () => {
        expect(COLUMN_TYPES.some(t => t.value === "formula")).toBe(false);
        expect(FILE_COLUMN_TYPES.some(t => t.value === "formula")).toBe(false);
        expect(COLUMN_TYPES_WITH_FORMULA.at(-1).value).toBe("formula");
        expect(typeLabel("formula")).toBe("Формула (вычисляется)");
    });
    it("проверка формы: у формулы должно быть выражение не длиннее 500 символов", () => {
        expect(validateColumns([formulaDraft()])).toBeNull();
        expect(validateColumns([formulaDraft({ formula: "   " })])).toMatch(/нет выражения/);
        expect(validateColumns([formulaDraft({ formula: "1".repeat(501) })])).toMatch(/длиннее 500/);
    });
    it("в запрос уходит формула без лишних пробелов и только у формул", () => {
        const [column, plain] = columnsPayload([formulaDraft({ formula: "  {Цена} * 2 " }), newColumnDraft({ name: "Название" })]);
        expect(column).toEqual({ name: "Сумма", data_type: "formula", formula: "{Цена} * 2" });
        expect(plain).toEqual({ name: "Название", data_type: "text" });
    });
    it("вставка колонки в формулу ставит пробел только когда он нужен", () => {
        expect(insertColumnRef("", "Цена")).toBe("{Цена}");
        expect(insertColumnRef("{Цена} *", "Количество")).toBe("{Цена} * {Количество}");
        expect(insertColumnRef("{Цена} * ", "Количество")).toBe("{Цена} * {Количество}");
        expect(insertColumnRef("(", "Цена")).toBe("({Цена}");
        expect(insertColumnRef("{Цена}", "Скидка")).toBe("{Цена} {Скидка}");
    });
    it("в подсказках колонки, которые можно использовать в формуле, без скобок в названии", () => {
        const names = referencableColumns([
            { name: "Цена", data_type: "number" }, { name: "Товар", data_type: "text" }, { name: "Итого", data_type: "formula" },
            { name: "Вес {кг}", data_type: "number" }, { name: "Метки", data_type: "multiselect" },
        ]).map(c => c.name);
        expect(names).toEqual(["Цена", "Товар", "Итого"]);
    });
});
