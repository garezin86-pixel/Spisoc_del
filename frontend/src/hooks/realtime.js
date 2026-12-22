// Подключение к WebSocket (/api/ws) без React: хук useWebSocket — тонкая обёртка. Вынесено, чтобы проверять тестами.
//
// Что исправлено по сравнению с прежним хуком:
//  · каждое подключение живёт в своём замыкании и после stop() больше не переподключается. Раньше после обновления
//    токена onclose старого сокета срабатывал позже и перепланировал переподключение со СТАРЫМ токеном: сервер
//    отвечал 403 каждые 3 секунды, пока вкладка открыта («WS auth failed: Signature has expired»);
//  · просроченный токен не отправляется на сервер: сначала запрашивается новый;
//  · сервер отклоняет подключение до рукопожатия (HTTP 403), браузер видит код 1006, а не 4001, поэтому причину по коду
//    не узнать; вместо бесконечных попыток раз в 3 секунды пауза растёт: 3, 6, 12 … 60 секунд, а после успеха сбрасывается.
import { isTokenExpired } from "../utils/token";

export const RETRY_MIN_MS = 3000;
export const RETRY_MAX_MS = 60000;
export const PING_EVERY_MS = 25000;
const OPEN = 1; // WebSocket.OPEN

/** Пауза перед следующей попыткой после `failures` неудач подряд. */
export const retryDelay = failures => Math.min(RETRY_MAX_MS, RETRY_MIN_MS * 2 ** Math.min(failures, 5));

export function realtimeUrl(token, location = globalThis.location) {
    const protocol = location.protocol === "https:" ? "wss:" : "ws:";
    return `${protocol}//${location.host}/api/ws?token=${encodeURIComponent(token)}`;
}

/**
 * Запускает подключение; возвращает stop(). `session` живёт дольше одного подключения (между обновлениями токена):
 * по нему видно, что соединение уже было, и повторное открытие сообщает «ws_reconnected» (события могли потеряться).
 * `refreshToken()` обновляет access-токен; новый токен приходит в хук через состояние App, и хук запускает подключение заново.
 */
export function startRealtime({
    token: initialToken, onEvent, session = { wasConnected: false }, refreshToken, buildUrl = realtimeUrl, createSocket = url => new WebSocket(url),
    now = Date.now,
}) {
    let token = initialToken;
    let alive = true;
    let socket = null;
    let retryTimer = null;
    let failures = 0;

    const pingTimer = setInterval(() => {
        if (socket?.readyState === OPEN) socket.send("ping");
    }, PING_EVERY_MS);

    const schedule = ms => {
        clearTimeout(retryTimer);
        retryTimer = setTimeout(open, ms);
    };

    function open() {
        if (!alive) return;
        if (isTokenExpired(token, now())) {
            // Сервер такой токен отклонит. Просим новый; если не вышло, сессия закончилась и ждём входа.
            Promise.resolve(refreshToken?.()).then(
                fresh => {
                    if (!alive) return;
                    if (typeof fresh === "string") token = fresh; // обычно App тоже получит новый токен и перезапустит хук
                    // Токен всё ещё «просрочен» (часы клиента убежали): не долбим сервер обновлением каждую секунду
                    schedule(isTokenExpired(token, now()) ? retryDelay(failures++) : 1000);
                },
                () => {}, // обновить не удалось: сессия закончилась, дальше решает вход заново
            );
            return;
        }
        const ws = createSocket(buildUrl(token));
        socket = ws;
        ws.onopen = () => {
            if (!alive) { ws.close(); return; }
            failures = 0;
            if (session.wasConnected) onEvent("ws_reconnected", null); // после обрыва часть событий потеряна
            session.wasConnected = true;
        };
        ws.onmessage = e => {
            if (!alive) return;
            try {
                const msg = JSON.parse(e.data);
                if (msg.event === "pong") return;
                onEvent(msg.event, msg.data);
            } catch { /* не JSON — пропускаем */ }
        };
        ws.onclose = () => {
            if (!alive || socket !== ws) return; // старое подключение не должно переподключать новое
            schedule(retryDelay(failures));
            failures += 1;
        };
        ws.onerror = () => ws.close();
    }

    open();

    return function stop() {
        alive = false;
        clearTimeout(retryTimer);
        clearInterval(pingTimer);
        socket?.close();
    };
}
