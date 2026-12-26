// Справка по формулам: всё, что понимает сервер (src/services/table_formula.py). Примеры проверяет
// tests/test_formula_help.py — пример, который сервер не принял бы, уронит тест.

export const FUNCTION_GROUPS = [
    {
        title: "Условия",
        items: [
            { name: "IF", ru: "ЕСЛИ", signature: "IF(условие; тогда; иначе)", text: "Одно из двух значений по условию.", example: 'IF({Долг} > 0; "должен"; "ок")' },
            { name: "AND", ru: "И", signature: "AND(условие; условие; …)", text: "Верно, когда верны все.", example: 'IF(AND({Долг} > 0; {Срок} < TODAY()); "просрочен"; "")' },
            { name: "OR", ru: "ИЛИ", signature: "OR(условие; условие; …)", text: "Верно, когда верно хотя бы одно.", example: 'IF(OR({Долг} > 1000; {Количество} > 10); "проверить"; "")' },
            { name: "NOT", ru: "НЕ", signature: "NOT(условие)", text: "Обратное условие; подходит и колонка-флажок.", example: 'IF(NOT({Оплачено}); "ждём оплату"; "оплачено")' },
        ],
    },
    {
        title: "Числа",
        items: [
            { name: "ROUND", ru: "ОКРУГЛ", signature: "ROUND(число; знаков)", text: "Округление; без второго аргумента — до целого.", example: "ROUND({Цена} * {Количество}; 2)" },
            { name: "ABS", ru: "МОДУЛЬ", signature: "ABS(число)", text: "Число без знака.", example: "ABS({Долг})" },
            { name: "MIN", ru: "МИН", signature: "MIN(a; b; …)", text: "Наименьшее из чисел или дат.", example: "MIN({Цена}; 100)" },
            { name: "MAX", ru: "МАКС", signature: "MAX(a; b; …)", text: "Наибольшее из чисел или дат.", example: "MAX({Долг}; 0)" },
        ],
    },
    {
        title: "Текст",
        items: [
            { name: "CONCAT", ru: "СЦЕПИТЬ", signature: "CONCAT(a; b; …)", text: "Склеивает тексты, числа и даты; пустое пропускает.", example: 'CONCAT({Город}; ", "; {Улица})' },
            { name: "UPPER", ru: "ПРОПИСН", signature: "UPPER(текст)", text: "Все буквы большие.", example: "UPPER({Город})" },
            { name: "LOWER", ru: "СТРОЧН", signature: "LOWER(текст)", text: "Все буквы маленькие.", example: "LOWER({Город})" },
            { name: "TRIM", ru: "СЖПРОБЕЛЫ", signature: "TRIM(текст)", text: "Убирает пробелы в начале и в конце.", example: "TRIM({Улица})" },
        ],
    },
    {
        title: "Даты",
        items: [
            { name: "TODAY", ru: "СЕГОДНЯ", signature: "TODAY()", text: "Сегодняшняя дата по Киеву. Пример — сколько дней до срока.", example: "{Срок} - TODAY()" },
            { name: "YEAR", ru: "ГОД", signature: "YEAR(дата)", text: "Год из даты.", example: "YEAR({Срок})" },
            { name: "MONTH", ru: "МЕСЯЦ", signature: "MONTH(дата)", text: "Номер месяца, 1–12.", example: "MONTH({Срок})" },
            { name: "DAY", ru: "ДЕНЬ", signature: "DAY(дата)", text: "Число месяца, 1–31.", example: "DAY({Срок})" },
        ],
    },
];

export const ALL_FUNCTIONS = FUNCTION_GROUPS.flatMap(g => g.items);

export const RULES = [
    "Колонка — в фигурных скобках: {Цена}. Текст — в двойных кавычках. Аргументы разделяет «;».",
    "Знаки: + − * / и сравнения = <> > < >= <=.",
    "Даты: {Срок} + 7 — через неделю, {Срок} - TODAY() — сколько дней осталось.",
    "Результат — число, текст или дата. Сравнение само по себе не результат: оберните его в IF.",
    "Пустая ячейка или деление на ноль дают пустой результат (CONCAT пустое пропускает).",
    "Можно ссылаться на другие формулы (без циклов, не длиннее 5). Нельзя — на связи и множественный выбор.",
];

/** Функция, внутри скобок которой заканчивается формула, и номер текущего аргумента; иначе null. */
export function currentCall(formula) {
    const stack = [];
    const text = String(formula ?? "").replace(/"(?:[^"]|"")*("|$)/g, '""').replace(/\{[^{}]*\}?/g, "x");
    for (const match of text.matchAll(/([A-Za-zА-Яа-яЁё_]*)\s*\(|\)|;/g)) {
        if (match[0] === ")") stack.pop();
        else if (match[0] === ";") { if (stack.length) stack[stack.length - 1].argument += 1; }
        else stack.push({ name: match[1].toUpperCase(), argument: 0 });
    }
    for (let i = stack.length - 1; i >= 0; i -= 1) {
        const found = ALL_FUNCTIONS.find(f => f.name === stack[i].name || f.ru === stack[i].name);
        if (found) return { ...found, argument: stack[i].argument };
    }
    return null;
}
