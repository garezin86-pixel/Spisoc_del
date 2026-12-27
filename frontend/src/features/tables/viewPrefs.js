// Личные настройки показа таблиц в браузере: плотность строк. И переход к строке по порядковому номеру.

export const DENSITIES = { compact: "Плотно", normal: "Обычно", comfortable: "Свободно" };
const KEY = "spisoc_tables_density";

export function loadDensity(storage = globalThis.localStorage) {
    try {
        const value = storage?.getItem(KEY);
        return value in DENSITIES ? value : "normal";
    } catch {
        return "normal";
    }
}

export function saveDensity(value, storage = globalThis.localStorage) {
    try {
        storage?.setItem(KEY, value);
    } catch {
        /* не запомнится */
    }
}

/** Где лежит строка с номером по порядку: { page, index } или null, если такого номера нет. */
export function rowPosition(text, total, pageSize) {
    const number = Number(String(text).trim());
    if (!Number.isInteger(number) || number < 1 || number > total) return null;
    return { page: Math.ceil(number / pageSize), index: (number - 1) % pageSize };
}

export const HOTKEYS = [
    ["Стрелки, Home, End", "перемещение по ячейкам"],
    ["Shift + стрелки", "выделить диапазон"],
    ["Enter, F2", "править ячейку"],
    ["Esc", "отменить правку, снять диапазон, выйти из полного экрана"],
    ["Delete", "очистить"],
    ["Пробел", "переключить флажок"],
    ["Ctrl + C, Ctrl + V", "копировать и вставить"],
    ["Ctrl + D", "заполнить вниз; в одной строке — взять значение сверху"],
    ["Ctrl + Z, Ctrl + Y", "отменить и повторить"],
    ["Alt + S", "поиск"],
    ["Alt + G", "перейти к строке"],
    ["Alt + F", "полный экран"],
];

/** Действие горячей клавиши экрана (не зависит от раскладки) или null. */
export function screenShortcut(e) {
    if (!e.altKey || e.ctrlKey || e.metaKey) return null;
    return { KeyS: "search", KeyG: "goto", KeyF: "fullscreen" }[e.code] ?? null;
}
