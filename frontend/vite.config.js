import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// В Docker (Codespace) бэкенд живёт в отдельном контейнере "app", поэтому
// "localhost" изнутри контейнера frontend указывает сам на себя, а не на
// бэкенд. Задаём target через переменную окружения VITE_API_PROXY_TARGET
// (прокидывается из docker-compose.codespace.yml), а для локальной
// Windows-разработки (run2.py, всё в одной ОС) оставляем дефолт localhost.
const API_PROXY_TARGET = process.env.VITE_API_PROXY_TARGET || "http://localhost:8000";

export default defineConfig({
    plugins: [react()],
    build: {
        rollupOptions: {
            output: {
                // Крупные библиотеки — отдельными именованными чанками. Они меняются редко, поэтому браузер держит их
                // в кэше между обновлениями приложения; а «charts» (recharts и его зависимости) к тому же грузится
                // только при открытии панели статистики или профиля, а не при входе.
                manualChunks(id) {
                    if (!id.includes("node_modules")) return undefined;
                    if (/node_modules\/(react|react-dom|scheduler)\//.test(id)) return "react";
                    if (/node_modules\/(recharts|d3-[^/]+|victory-vendor|es-toolkit|decimal\.js-light|@reduxjs|redux|react-redux|reselect|immer|internmap|use-sync-external-store|clsx|tiny-invariant|eventemitter3)\//.test(id)) return "charts";
                    return undefined;
                },
            },
        },
    },
    // Тесты чистой логики (npm test): без браузера, поэтому окружение node
    test: {
        environment: "node",
        include: ["src/**/*.test.{js,jsx}"],
    },
    server: {
        proxy: {
            "/api": {
                target: API_PROXY_TARGET,
                changeOrigin: true,
                ws: true, // без этого /api/ws не апгрейдится до WebSocket — handshake виснет по таймауту
            },
            // SQLAdmin живёт на бэкенде. Ссылка "Админка" в меню относительная ("/admin/"),
            // поэтому в разработке проксируем её туда же. changeOrigin НЕ включаем: админка
            // строит абсолютные URL редиректов из заголовка Host, и с исходным Host они
            // остаются на адресе Vite, а не уводят на :8000.
            "/admin": {
                target: API_PROXY_TARGET,
            },
            // Локальное хранилище вложений — download-эндпоинт отдаёт
            // 302-редирект на относительный /attachments-storage/..., и без
            // этого правила Vite ловит его как неизвестный путь и отдаёт
            // index.html вместо файла (SPA fallback).
            "/attachments-storage": {
                target: API_PROXY_TARGET,
                changeOrigin: true,
            },
        },
    },
});
