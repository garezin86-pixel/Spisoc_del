export const STATUS_LIST = [
    { key: "backlog", label: "Очередь", icon: "📥", color: "#6b7280" },
    { key: "todo", label: "Новые", icon: "🆕", color: "#7c6af0" },
    { key: "in_progress", label: "В работе", icon: "🚧", color: "#f59e0b" },
    { key: "review", label: "На проверке", icon: "🔎", color: "#3b82f6" },
    { key: "done", label: "Готово", icon: "✅", color: "#22c55e" },
];


export const STATUS_META = Object.fromEntries(STATUS_LIST.map(s => [s.key, s]));

// Выпадающее меню выбора статуса — заменяет кнопки "Вперёд"/"Назад"

// Единый источник истины о завершённости задачи — её статус. Поля `is_done` у задачи в API нет (оно есть только у
// пунктов чек-листа): проверка `task.is_done` после загрузки страницы всегда давала «не готово».
export const isTaskDone = task => task?.status === "done";

/** Показатели списка задач: всего, готово, в работе и процент готовых. */
export function taskStats(tasks) {
    const total = tasks.length;
    const done = tasks.filter(isTaskDone).length;
    return { total, done, pending: total - done, percent: total > 0 ? Math.round((done / total) * 100) : 0 };
}
