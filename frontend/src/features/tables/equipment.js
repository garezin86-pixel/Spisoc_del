// Оборудование сделки в карточке (этап 7.6): ввод цены, проверка названия, права, итог по позициям.
// Без React и без браузера — покрыто тестами (equipment.test.js).

export const MAX_ITEMS = 100; // как на сервере: до 100 позиций в сделке
export const MAX_NAME = 200;
const MAX_INTEGER_DIGITS = 12; // Money: 14 знаков всего, из них 2 после запятой

/** Цена из текста: «1 234,50» → 1234.5; пусто — цена не указана (null). Ошибка — понятный текст. */
export function parsePrice(text) {
    const raw = String(text ?? "").trim();
    if (!raw) return { ok: true, value: null };
    const normalized = raw.replace(/\s/g, "").replace(",", ".");
    if (!/^\d+(\.\d+)?$/.test(normalized)) return { ok: false, error: "Цена — неотрицательное число" };
    const [integer, fraction = ""] = normalized.split(".");
    if (fraction.length > 2) return { ok: false, error: "Не больше двух знаков после запятой" };
    if (integer.replace(/^0+(?=\d)/, "").length > MAX_INTEGER_DIGITS) return { ok: false, error: "Цена слишком большая" };
    return { ok: true, value: Number(normalized) };
}

/** Название: не пустое, не длиннее 200 символов. Возвращает очищенное название или ошибку. */
export function parseItemName(text) {
    const name = String(text ?? "").trim();
    if (!name) return { ok: false, error: "Введите название оборудования" };
    if (name.length > MAX_NAME) return { ok: false, error: `Название не длиннее ${MAX_NAME} символов` };
    return { ok: true, value: name };
}

/** Новая позиция для POST: `{ name, price }` или ошибка. */
export function newItemPayload({ name, priceText }) {
    const n = parseItemName(name);
    if (!n.ok) return n;
    const p = parsePrice(priceText);
    if (!p.ok) return p;
    return { ok: true, value: { name: n.value, price: p.value } };
}

/** Что изменилось в позиции: только изменённые поля для PATCH (`price: null` очищает цену). Пустой patch — менять нечего. */
export function itemPatch(item, { name, priceText }) {
    const n = parseItemName(name);
    if (!n.ok) return n;
    const p = parsePrice(priceText);
    if (!p.ok) return p;
    const patch = {};
    if (n.value !== item.name) patch.name = n.value;
    if (p.value !== (item.price ?? null)) patch.price = p.value;
    return { ok: true, value: patch };
}

/** Текст цены для поля ввода: число с запятой, пусто — пустая строка. */
export const priceDraft = price => (price === null || price === undefined ? "" : String(price).replace(".", ","));

/**
 * Можно ли менять оборудование сделки. Как на сервере: ответственный, admin и manager; после закрытия сделки
 * (стадии Успех и Отказ, `closed_at`) — только admin и manager. Сервер проверяет сам; это чтобы не предлагать невозможное.
 */
export function itemsAccess({ deal, canManage = false, currentUserId = null }) {
    const isOwner = deal.owner_id != null && deal.owner_id === currentUserId;
    if (!canManage && !isOwner) return { allowed: false, reason: "Оборудование правит ответственный по сделке, admin или manager." };
    if (deal.closed_at && !canManage) return { allowed: false, reason: "Сделка закрыта: оборудование меняют только admin и manager." };
    return { allowed: true, reason: null };
}

/** Сумма цен позиций (позиции без цены не входят) и сколько позиций с ценой. Цена позиций сумму сделки не меняет. */
export function itemsTotal(items) {
    const priced = items.filter(i => i.price !== null && i.price !== undefined);
    const cents = priced.reduce((sum, i) => sum + Math.round(Number(i.price) * 100), 0);
    return { amount: cents / 100, priced: priced.length };
}
