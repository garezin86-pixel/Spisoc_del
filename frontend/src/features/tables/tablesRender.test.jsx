import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { CellEditor } from "./CellEditor";
import { ColumnPicker } from "./ColumnPicker";
import { DataGrid } from "./DataGrid";
import { FilterBar } from "./FilterBar";
import { TablesTab } from "./TablesTab";

// Проверяем разметку без браузера: компоненты не падают на реальных данных и отдают нужные атрибуты и подписи.
// Поведение при кликах (добавить фильтр, открыть меню) требует DOM (jsdom + Testing Library) и здесь не проверяется.
const col = (key, type = "text", extra = {}) => ({ key, label: key, type, sortable: true, filterable: true, ops: ["eq"], ...extra });
const html = element => renderToStaticMarkup(element);

describe("DataGrid", () => {
    const columns = [
        col("name", "text", { label: "Название" }),
        col("amount", "number", { label: "Сумма" }),
        col("owner_name", "text", { label: "Менеджер", linked: true }),
        col("closed_at", "date", { label: "Закрыта", sortable: false }),
    ];
    const items = [
        { _id: 1, name: "Роутер X", amount: 1234.5, owner_name: "Иванов", closed_at: "2026-11-21" },
        { _id: 2, name: "ONU", amount: null, owner_name: null, closed_at: null },
    ];

    it("рисует заголовки, значения по типам и прочерк для пустых", () => {
        const out = html(<DataGrid columns={columns} items={items} sort={[]} onSort={() => {}} loading={false} />);
        for (const label of ["Название", "Сумма", "Менеджер", "Закрыта"]) expect(out).toContain(label);
        expect(out).toContain("Роутер X");
        expect(out).toContain("21.11.2026");
        expect(out).toMatch(/1\s234,5/u);
        expect(out.match(/tbl-empty/g)).toHaveLength(3); // сумма, менеджер и дата второй строки
        expect(out.match(/<tr/g)).toHaveLength(3); // шапка и две строки
    });

    it("помечает сортировку, колонки только для чтения и числа", () => {
        const out = html(<DataGrid columns={columns} items={items} sort={[{ field: "amount", direction: "desc" }]} onSort={() => {}} loading={false} />);
        expect(out).toContain('aria-sort="descending"');
        expect(out).toContain('aria-sort="none"');
        expect(out).toContain("▼");
        expect(out).toContain("🔒"); // «Менеджер» — из связанной записи
        expect(out).toContain('class="tbl-num"');
        expect(out).toContain("tbl-linked");
    });

    it("колонку без сортировки нельзя нажать, при загрузке таблица помечается занятой", () => {
        const out = html(<DataGrid columns={columns} items={items} sort={[]} onSort={() => {}} loading />);
        expect(out).toContain("tbl-wrap is-loading");
        expect(out).toContain('aria-busy="true"');
        expect(out).toMatch(/<button[^>]*disabled=""[^>]*>\s*<span>Закрыта/u);
    });

    it("не экранирует кириллицу, но экранирует разметку из данных", () => {
        const out = html(<DataGrid columns={[col("name")]} items={[{ _id: 1, name: "<b>Ромашка</b>" }]} sort={[]} onSort={() => {}} loading={false} />);
        expect(out).toContain("&lt;b&gt;Ромашка&lt;/b&gt;");
        expect(out).not.toContain("<b>Ромашка");
    });
});

describe("FilterBar", () => {
    const columns = [
        col("name", "text", { label: "Название", ops: ["eq", "contains"] }),
        col("amount", "number", { label: "Сумма", ops: ["eq", "gte", "is_null"] }),
        col("id", "number", { label: "№", filterable: false, ops: [] }),
    ];
    const noop = () => {};

    it("не показывается, если фильтровать нечем", () => {
        expect(html(<FilterBar columns={[columns[2]]} filters={[]} onAdd={noop} onRemove={noop} onClear={noop} />)).toBe("");
    });

    it("предлагает только фильтруемые колонки и условия первой из них", () => {
        const out = html(<FilterBar columns={columns} filters={[]} onAdd={noop} onRemove={noop} onClear={noop} />);
        expect(out).toContain("Название");
        expect(out).toContain("Сумма");
        expect(out).not.toContain(">№<");
        expect(out).toContain("равно");
        expect(out).toContain("содержит");
        expect(out).not.toContain("Сбросить всё"); // фильтров нет — кнопка не нужна
    });

    it("активные условия показываются чипами с кнопкой удаления", () => {
        const filters = [{ field: "amount", op: "gte", value: 100 }, { field: "name", op: "contains", value: "роутер" }];
        const out = html(<FilterBar columns={columns} filters={filters} onAdd={noop} onRemove={noop} onClear={noop} />);
        expect(out).toContain("Сумма не меньше 100");
        expect(out).toContain("Название содержит роутер");
        expect(out.match(/aria-label="Убрать условие"/g)).toHaveLength(2);
        expect(out).toContain("Сбросить всё");
    });
});

describe("ColumnPicker", () => {
    it("закрытое меню показывает только кнопку с числом видимых колонок", () => {
        const all = [col("a"), col("b"), col("c")];
        const out = html(<ColumnPicker allColumns={all} keys={["a", "c"]} onToggle={() => {}} onMove={() => {}} onReset={() => {}} />);
        expect(out).toContain("Колонки · 2");
        expect(out).not.toContain("tbl-popover");
    });
});

describe("TablesTab", () => {
    it("до ответа сервера показывает загрузку, а не падает без источников", () => {
        expect(html(<TablesTab token="t" />)).toContain("Загрузка");
    });
});

describe("DataGrid: правка", () => {
    const columns = [col("name", "text", { label: "Название" }), col("owner_id", "user", { label: "Менеджер (id)" })];
    const items = [{ _id: 7, name: "Роутер", owner_id: 5 }];
    const base = { columns, items, sort: [], onSort: () => {}, loading: false };

    it("без права на правку ячейки не помечаются редактируемыми", () => {
        expect(html(<DataGrid {...base} />)).not.toContain("tbl-editable");
    });

    it("редактируемые, с ошибкой и ожидающие сохранения ячейки получают свои классы", () => {
        const out = html(
            <DataGrid {...base} editable={() => true} cellErrors={{ "7:name": "Нет прав править эту запись" }} pending={{ "7:owner_id": true }} />,
        );
        expect(out).toContain("tbl-editable");
        expect(out).toContain("tbl-cell-error");
        expect(out).toContain('title="Нет прав править эту запись"'); // причина видна при наведении
        expect(out).toContain("tbl-pending");
    });

    it("колонка пользователя показывает имя, а если пользователя нет в списке — #id", () => {
        expect(html(<DataGrid {...base} usersById={{ 5: "Иванов" }} />)).toContain("Иванов");
        expect(html(<DataGrid {...base} usersById={{}} />)).toContain("#5");
    });

    it("сетка доступна с клавиатуры", () => {
        const out = html(<DataGrid {...base} />);
        expect(out).toContain('tabindex="0"');
        expect(out).toContain('role="grid"');
    });
});

describe("CellEditor", () => {
    const render = (column, value, extra = {}) =>
        html(<CellEditor column={column} value={value} users={[]} onCommit={() => ({ ok: true })} onCancel={() => {}} {...extra} />);

    it("текст и число: начальное значение, число с запятой", () => {
        expect(render(col("f", "text"), "Роутер")).toContain('value="Роутер"');
        expect(render(col("f", "number"), 1234.5)).toContain('value="1234,5"');
        expect(render(col("f", "number"), 1234.5)).toContain('inputMode="decimal"');
        expect(render(col("f", "text"), null)).toContain('value=""');
    });

    it("набор текста с клавиатуры заменяет прежнее значение", () => {
        expect(render(col("f", "text"), "Роутер", { initialText: "О" })).toContain('value="О"');
    });

    it("дата — поле даты", () => {
        expect(render(col("f", "date"), "2026-11-21")).toContain('type="date"');
    });

    it("список: значения колонки и пустой вариант", () => {
        const out = render(col("f", "select", { options: ["Новый", "БУ"] }), "БУ");
        expect(out).toContain("<select");
        expect(out).toContain("— пусто —");
        expect(out).toContain('<option value="Новый">Новый</option>');
        expect(out).toContain('value="БУ"');
    });

    it("пользователь: выбор из списка пользователей и вариант «не назначен»", () => {
        const out = render(col("f", "user"), 5, { users: [{ id: 5, username: "Иванов" }, { id: 6, username: "Петров" }] });
        expect(out).toContain("— не назначен —");
        expect(out).toMatch(/<option value="5"[^>]*selected[^>]*>Иванов<\/option>/u); // текущий менеджер выбран
        expect(out).toContain('<option value="6">Петров</option>');
    });

    it("при показе ошибки нет, пока значение не отвергнуто", () => {
        expect(render(col("f", "text"), "x")).not.toContain("tbl-editor-error");
    });
});
