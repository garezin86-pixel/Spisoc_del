// Управление своими полями клиентов и сделок (этап 7.6): какая сущность у таблицы, проверка новых полей,
// изменения поля. Без React и без браузера — покрыто тестами (customFields.test.js).
import { optionsText, parseOptions, validateColumns } from "./userTables";

export const MAX_FIELDS = 30; // как MAX_FIELDS_PER_ENTITY на сервере

export const ENTITIES = [
    { value: "client", label: "Клиенты" },
    { value: "deal", label: "Сделки" },
];

/**
 * Какие свои поля относятся к таблице: у клиентов — поля клиента, у сделок и оборудования — поля сделки
 * (поля клиента показаны в них только для чтения). У самостоятельных таблиц своих полей нет — их колонки правятся в настройках таблицы.
 */
export function entityForSource(source) {
    if (source === "clients") return "client";
    if (source === "deals" || source === "deal_items") return "deal";
    return null;
}

/** Поле сервера в форму колонки (для общих компонентов): тип лежит в data_type. */
export const fieldAsColumn = field => ({ id: field.id, name: field.name, data_type: field.field_type, options: field.options, position: field.position });

/** Ошибка новых полей до отправки (с учётом уже существующих, лимита и повторов) или null. */
export function validateNewFields(existing, drafts) {
    const filled = drafts.filter(d => d.name.trim());
    if (!filled.length) return "Введите название поля";
    if (existing.length + filled.length > MAX_FIELDS) return `Не больше ${MAX_FIELDS} своих полей на одну сущность`;
    const taken = existing.map(f => ({ name: f.name, data_type: f.field_type, optionsText: optionsText(f.options) }));
    return validateColumns([...taken, ...filled]);
}

/** Тело POST /custom-fields. */
export function fieldPayload(entityType, draft) {
    const body = { entity_type: entityType, name: draft.name.trim(), field_type: draft.data_type };
    if (draft.data_type === "select") body.options = parseOptions(draft.optionsText);
    return body;
}

/** Сколько ещё полей можно добавить. */
export const fieldsLeft = existing => Math.max(0, MAX_FIELDS - existing.length);
