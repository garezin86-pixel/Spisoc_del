// Буфер обмена в формате Excel (этап 10): разбор вставленного текста в таблицу значений и обратно.
// Excel и Google Таблицы кладут в буфер текст: ячейки через табуляцию, строки через перевод строки; ячейку с табуляцией,
// переводом строки или кавычкой заключают в кавычки, а кавычку внутри удваивают. Без React и без браузера — покрыто
// тестами (clipboard.test.js).

/**
 * Текст из буфера → строки × ячейки. Хвостовой перевод строки (Excel добавляет его всегда) не даёт пустой строки;
 * пустые ячейки остаются пустыми строками. Текст без табуляций и переводов строк — одна ячейка.
 */
export function parseClipboard(text) {
    const source = String(text ?? "");
    if (source === "") return [];
    const rows = [];
    let row = [];
    let cell = "";
    let quoted = false; // внутри кавычек
    let wasQuoted = false; // ячейка началась с кавычки
    let i = 0;
    const endCell = () => { row.push(cell); cell = ""; wasQuoted = false; };
    const endRow = () => { endCell(); rows.push(row); row = []; };
    while (i < source.length) {
        const ch = source[i];
        if (quoted) {
            if (ch === '"') {
                if (source[i + 1] === '"') { cell += '"'; i += 2; continue; }
                quoted = false;
            } else {
                cell += ch;
            }
        } else if (ch === '"' && cell === "" && !wasQuoted) {
            quoted = true;
            wasQuoted = true;
        } else if (ch === "\t") {
            endCell();
        } else if (ch === "\r") {
            if (source[i + 1] === "\n") i += 1;
            endRow();
        } else if (ch === "\n") {
            endRow();
        } else {
            cell += ch;
        }
        i += 1;
    }
    if (cell !== "" || row.length > 0 || wasQuoted) endRow(); // последняя строка без перевода строки
    return rows;
}

const needsQuotes = text => /[\t\r\n"]/.test(text);

/** Строки × ячейки → текст для буфера (то, что понимают Excel и наш разбор). */
export function toClipboardText(matrix) {
    return matrix.map(row => row.map(cell => {
        const text = String(cell ?? "");
        return needsQuotes(text) ? `"${text.replace(/"/g, '""')}"` : text;
    }).join("\t")).join("\n");
}
