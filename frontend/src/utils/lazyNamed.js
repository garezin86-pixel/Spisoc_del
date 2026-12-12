import { lazy } from "react";

const RELOAD_KEY = "spisok_chunk_reload_at";
const RELOAD_COOLDOWN_MS = 15000;

// Браузерные сообщения об ошибке загрузки динамического модуля (Chromium, Firefox, Safari и сборщик).
const CHUNK_ERROR = /Failed to fetch dynamically imported module|Importing a module script failed|error loading dynamically imported module|ChunkLoadError/i;

export function isChunkLoadError(err) {
    return CHUNK_ERROR.test(String(err?.message || err || ""));
}

// Вкладка, открытая до обновления сервера, ссылается на файлы со старыми хэшами в имени: их уже нет, и переход на
// вкладку падает. Решение — один раз перезагрузить страницу (подтянется новый index.html). Защита от цикла: не чаще
// раза в RELOAD_COOLDOWN_MS; если и после перезагрузки чанка нет, пользователь увидит сообщение с кнопкой.
export function shouldReloadAfterChunkError(storage, now = Date.now()) {
    try {
        const last = Number(storage.getItem(RELOAD_KEY) || 0);
        if (now - last < RELOAD_COOLDOWN_MS) return false;
        storage.setItem(RELOAD_KEY, String(now));
        return true;
    } catch {
        return false;
    }
}

// Загрузка модуля и выбор именованного экспорта; при устаревшем чанке — один раз перезагружает страницу.
export function loadNamed(loader, name) {
    return loader()
        .then(module => {
            if (typeof module?.[name] !== "function") throw new Error(`В модуле нет экспорта «${name}»`);
            return { default: module[name] };
        })
        .catch(err => {
            if (isChunkLoadError(err) && typeof window !== "undefined" && shouldReloadAfterChunkError(window.sessionStorage)) {
                window.location.reload();
                return new Promise(() => {}); // страница перезагружается — не показываем промежуточную ошибку
            }
            throw err;
        });
}

// Ленивая загрузка именованного экспорта: lazyNamed(() => import("./features/X"), "X").
export function lazyNamed(loader, name) {
    return lazy(() => loadNamed(loader, name));
}
