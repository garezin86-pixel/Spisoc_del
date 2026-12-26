// Новые типы колонок: наборы для настроек, отображение и безопасные ссылки.

export const NUMERIC_TYPES = ["number", "money", "percent"];
export const OPTION_TYPES = ["select", "multiselect"];
export const LENGTH_TYPES = ["text", "long_text"];
export const CURRENCIES = ["UAH", "USD", "EUR"];

/** Адрес для ссылки или null. Открываются только http(s), mailto и tel — остальное остаётся текстом. */
export function linkHref(value, format) {
    if (typeof value !== "string" || !value) return null;
    if (format === "url") return /^https?:\/\//i.test(value) ? value : null;
    if (format === "email") return /^[^\s@?&#:]+@[^\s@?&#:]+$/.test(value) ? `mailto:${value}` : null;
    if (format === "phone") {
        const digits = value.replace(/[^\d+]/g, "");
        return digits ? `tel:${digits}` : null;
    }
    return null;
}

/** Убирает знаки %, ₴, $, € и названия валют из введённого или вставленного числа. */
export const stripUnits = text => text.replace(/грн\.?|uah|usd|eur|₴|\$|€|%/gi, "");
