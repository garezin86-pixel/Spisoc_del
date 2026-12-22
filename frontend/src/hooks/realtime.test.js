import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PING_EVERY_MS, RETRY_MAX_MS, RETRY_MIN_MS, realtimeUrl, retryDelay, startRealtime } from "./realtime";

const b64 = obj => Buffer.from(JSON.stringify(obj)).toString("base64url");
const NOW = 1_800_000_000_000; // мс; токены в тестах считаются относительно него
const jwt = expInSeconds => `h.${b64({ sub: "1", exp: Math.floor(NOW / 1000) + expInSeconds })}.s`;
const VALID = jwt(3600);
const EXPIRED = jwt(-60);

class FakeSocket {
    static all = [];
    constructor(url) { this.url = url; this.readyState = 0; this.sent = []; this.closed = false; FakeSocket.all.push(this); }
    send(x) { this.sent.push(x); }
    close() { this.closed = true; this.readyState = 3; }
    open() { this.readyState = 1; this.onopen?.(); }
    message(obj) { this.onmessage?.({ data: JSON.stringify(obj) }); }
    drop() { this.readyState = 3; this.onclose?.({ code: 1006 }); }
}
const start = (opts = {}) => {
    const events = [];
    const stop = startRealtime({
        token: VALID, onEvent: (e, d) => events.push([e, d]), createSocket: url => new FakeSocket(url), buildUrl: t => `ws://h/api/ws?token=${t}`,
        now: () => NOW, ...opts,
    });
    return { events, stop };
};

beforeEach(() => { vi.useFakeTimers(); FakeSocket.all = []; });
afterEach(() => vi.useRealTimers());

describe("подключение и события", () => {
    it("подключается с токеном и передаёт события, pong и мусор пропускает", () => {
        const { events } = start();
        const [ws] = FakeSocket.all;
        expect(ws.url).toContain(VALID);
        ws.open();
        ws.message({ event: "task_updated", data: { id: 5 } });
        ws.message({ event: "pong", data: {} });
        ws.onmessage({ data: "не json" });
        expect(events).toEqual([["task_updated", { id: 5 }]]);
    });
    it("токен в адресе кодируется", () => {
        expect(realtimeUrl("a+b/c=", { protocol: "https:", host: "x.ru" })).toBe("wss://x.ru/api/ws?token=a%2Bb%2Fc%3D");
        expect(realtimeUrl("t", { protocol: "http:", host: "localhost:5173" })).toBe("ws://localhost:5173/api/ws?token=t");
    });
    it("ping уходит раз в 25 секунд и только по открытому сокету", () => {
        start();
        const [ws] = FakeSocket.all;
        vi.advanceTimersByTime(PING_EVERY_MS);
        expect(ws.sent).toEqual([]); // ещё не открыт
        ws.open();
        vi.advanceTimersByTime(PING_EVERY_MS);
        expect(ws.sent).toEqual(["ping"]);
    });
    it("«ws_reconnected» только при повторном открытии, а не при первом", () => {
        const { events } = start();
        FakeSocket.all[0].open();
        expect(events).toEqual([]);
        FakeSocket.all[0].drop();
        vi.advanceTimersByTime(RETRY_MIN_MS);
        FakeSocket.all[1].open();
        expect(events).toEqual([["ws_reconnected", null]]);
    });
});

describe("пауза между попытками", () => {
    it("растёт 3, 6, 12 … до 60 секунд и не больше", () => {
        expect([0, 1, 2, 3, 4, 5, 6, 20].map(retryDelay)).toEqual([3000, 6000, 12000, 24000, 48000, RETRY_MAX_MS, RETRY_MAX_MS, RETRY_MAX_MS]);
    });
    it("после обрыва сокет открывается заново не раньше паузы, а после успешного открытия счёт неудач обнуляется", () => {
        start();
        FakeSocket.all[0].drop();
        vi.advanceTimersByTime(RETRY_MIN_MS - 1);
        expect(FakeSocket.all).toHaveLength(1);
        vi.advanceTimersByTime(1);
        expect(FakeSocket.all).toHaveLength(2);
        FakeSocket.all[1].drop(); // вторая неудача подряд: пауза 6 с
        vi.advanceTimersByTime(RETRY_MIN_MS * 2 - 1);
        expect(FakeSocket.all).toHaveLength(2);
        vi.advanceTimersByTime(1);
        expect(FakeSocket.all).toHaveLength(3);
        FakeSocket.all[2].open();
        FakeSocket.all[2].drop(); // после успеха снова 3 с
        vi.advanceTimersByTime(RETRY_MIN_MS);
        expect(FakeSocket.all).toHaveLength(4);
    });
});

describe("остановка (регрессия: бесконечные 403 со старым токеном)", () => {
    it("stop() закрывает сокет и гасит переподключение", () => {
        const { stop } = start();
        const [ws] = FakeSocket.all;
        ws.open();
        stop();
        expect(ws.closed).toBe(true);
        ws.drop();
        vi.advanceTimersByTime(RETRY_MAX_MS * 2);
        expect(FakeSocket.all).toHaveLength(1);
    });
    it("запоздавший onclose старого сокета не переподключает его со старым токеном, когда уже работает новый", () => {
        const old = start({ token: VALID });
        const oldSocket = FakeSocket.all[0];
        oldSocket.open();
        old.stop(); // токен обновился, хук перезапускается
        const fresh = start({ token: jwt(7200) });
        const freshSocket = FakeSocket.all[1];
        freshSocket.open();
        oldSocket.drop(); // браузер доставляет onclose старого сокета уже после запуска нового
        vi.advanceTimersByTime(RETRY_MAX_MS * 2);
        expect(FakeSocket.all).toHaveLength(2); // новых подключений со старым токеном нет
        expect(FakeSocket.all.filter(s => s.url.includes(VALID))).toHaveLength(1);
        fresh.stop();
    });
});

describe("просроченный токен", () => {
    it("на сервер не отправляется: сначала обновление, затем подключение с новым токеном", async () => {
        const newToken = jwt(3600);
        const refreshToken = vi.fn(async () => newToken);
        start({ token: EXPIRED, refreshToken });
        expect(FakeSocket.all).toHaveLength(0);
        expect(refreshToken).toHaveBeenCalledTimes(1);
        await vi.advanceTimersByTimeAsync(1000);
        expect(FakeSocket.all).toHaveLength(1);
        expect(FakeSocket.all[0].url).toContain(newToken);
    });
    it("если обновить не удалось (сессия кончилась), попыток подключения нет вовсе", async () => {
        const refreshToken = vi.fn(async () => { throw new Error("Refresh failed"); });
        start({ token: EXPIRED, refreshToken });
        await vi.advanceTimersByTimeAsync(RETRY_MAX_MS * 3);
        expect(FakeSocket.all).toHaveLength(0);
        expect(refreshToken).toHaveBeenCalledTimes(1);
    });
    it("если и после обновления токен «просрочен» (часы клиента убежали), не обновляет его каждую секунду", async () => {
        const refreshToken = vi.fn(async () => EXPIRED);
        start({ token: EXPIRED, refreshToken });
        await vi.advanceTimersByTimeAsync(RETRY_MIN_MS * 1.5);
        expect(refreshToken.mock.calls.length).toBeLessThanOrEqual(2);
    });
    it("токен, который истекает через несколько секунд, тоже считается просроченным (запас)", () => {
        const refreshToken = vi.fn(async () => jwt(3600));
        start({ token: jwt(5), refreshToken });
        expect(FakeSocket.all).toHaveLength(0);
        expect(refreshToken).toHaveBeenCalled();
    });
    it("stop() во время обновления токена не открывает сокет", async () => {
        let release;
        const refreshToken = vi.fn(() => new Promise(r => { release = r; }));
        const { stop } = start({ token: EXPIRED, refreshToken });
        stop();
        release(jwt(3600));
        await vi.advanceTimersByTimeAsync(5000);
        expect(FakeSocket.all).toHaveLength(0);
    });
});
