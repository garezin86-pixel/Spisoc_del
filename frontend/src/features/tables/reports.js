// Сводка и выгрузка таблиц (этап 9): какие колонки годятся для группировки, подписи групп, колонки валют,
// адреса выгрузки, право на выгрузку. Без React и без браузера — покрыто тестами (reports.test.js).
import { filtersParam } from "./filterTree";

const USER_TABLE_PREFIX = "uct_"; // как на сервере: самостоятельные таблицы — источники uct_<id>

export const NO_GROUP_LABEL = "Не указан";
export const MODES = { table: "table", report: "report", groups: "groups" };

const STAGE_KIND_LABELS = { open: "В работе", won: "Выиграна", lost: "Проиграна" };
const CLIENT_TYPE_LABELS = { company: "Компания", person: "Частное лицо" };
const CLIENT_STATUS_LABELS = { active: "Активный", inactive: "Неактивный", blacklisted: "Чёрный список" };
const VALUE_LABELS = { stage_kind: STAGE_KIND_LABELS, client_type: CLIENT_TYPE_LABELS, status: CLIENT_STATUS_LABELS };

/** Колонки, по которым можно строить сводку. */
export const groupableColumns = meta => meta.columns.filter(c => c.groupable);

/** Колонка группировки по умолчанию: менеджер, иначе первая подходящая; null — сводку строить не по чему. */
export function defaultGroupBy(meta) {
    const columns = groupableColumns(meta);
    return (columns.find(c => c.key === "owner_name") ?? columns[0])?.key ?? null;
}

/** Выбранная колонка, если она ещё годится (поле могли удалить), иначе колонка по умолчанию. */
export function validGroupBy(meta, groupBy) {
    return groupableColumns(meta).some(c => c.key === groupBy) ? groupBy : defaultGroupBy(meta);
}

/** Подпись группы: нет значения — «Не указан», известные значения списков — по-русски, остальное как есть. */
export function groupTitle(group, columnKey) {
    if (group.label === null || group.label === undefined) return NO_GROUP_LABEL;
    return VALUE_LABELS[columnKey]?.[group.label] ?? group.label;
}

/** Валюты, в которых есть суммы (по алфавиту): из них делаются колонки сводки. */
export function currencyColumns(report) {
    return [...new Set([...report.groups, report.total].flatMap(g => g.totals.map(t => t.currency)))].sort();
}

/** Сумма группы в валюте или null, если в этой валюте у группы сумм нет. */
export function totalIn(group, currency) {
    return group.totals.find(t => t.currency === currency) ?? null;
}

/** Выгрузить может admin и manager; самостоятельную таблицу — тот, кто её видит (как на сервере). */
export const canExport = ({ source, canManage }) => source.startsWith(USER_TABLE_PREFIX) || canManage;

/** Форматы выгрузки; CSV сервер отдаёт по умолчанию, поэтому в адрес он не попадает. */
export const EXPORT_FORMATS = { csv: { label: "CSV", ext: "csv" }, xlsx: { label: "XLSX", ext: "xlsx" } };

/** Адрес выгрузки текущей таблицы: те же колонки, фильтры, сортировка и поиск, что на экране. */
export function exportPath(source, { keys, filters, sort, search = "", format = "csv" }) {
    const params = new URLSearchParams();
    if (keys.length) params.set("columns", keys.join(","));
    const where = filtersParam(filters);
    if (where) params.set("filters", where);
    if (sort.length) params.set("sort", JSON.stringify(sort));
    if (search.trim()) params.set("search", search.trim());
    if (format === "xlsx") params.set("format", "xlsx");
    const query = params.toString();
    return `/tables/${encodeURIComponent(source)}/export${query ? `?${query}` : ""}`;
}

/** Адрес выгрузки сводки. */
export function reportExportPath(source, { groupBy, filters, format = "csv" }) {
    const params = new URLSearchParams({ group_by: groupBy });
    const where = filtersParam(filters);
    if (where) params.set("filters", where);
    if (format === "xlsx") params.set("format", "xlsx");
    return `/tables/${encodeURIComponent(source)}/report/export?${params}`;
}

/** Имя файла, если сервер его не прислал. */
export const exportFallbackName = (source, report = false, format = "csv") =>
    `${report ? "report" : "table"}_${source}.${EXPORT_FORMATS[format]?.ext ?? "csv"}`;
