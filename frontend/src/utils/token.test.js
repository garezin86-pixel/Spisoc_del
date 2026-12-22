import { describe, expect, it } from "vitest";
import { decodeToken, isTokenExpired } from "./token";

const jwt = payload => `h.${Buffer.from(JSON.stringify(payload)).toString("base64url")}.s`;
const NOW = 1_800_000_000_000;
const exp = seconds => Math.floor(NOW / 1000) + seconds;

describe("isTokenExpired", () => {
    it("действующий токен не просрочен, истёкший просрочен", () => {
        expect(isTokenExpired(jwt({ exp: exp(3600) }), NOW)).toBe(false);
        expect(isTokenExpired(jwt({ exp: exp(-1) }), NOW)).toBe(true);
    });
    it("запас: токен, истекающий через несколько секунд, уже считается просроченным", () => {
        expect(isTokenExpired(jwt({ exp: exp(5) }), NOW)).toBe(true);
        expect(isTokenExpired(jwt({ exp: exp(30) }), NOW)).toBe(false);
        expect(isTokenExpired(jwt({ exp: exp(30) }), NOW, 60)).toBe(true);
    });
    it("токен без exp, пустой или нечитаемый не считается просроченным: решает сервер", () => {
        expect(isTokenExpired(jwt({ sub: "1" }), NOW)).toBe(false);
        expect(isTokenExpired("мусор", NOW)).toBe(false);
        expect(isTokenExpired(null, NOW)).toBe(false);
    });
});

describe("decodeToken", () => {
    it("читает русские символы в имени", () => {
        expect(decodeToken(jwt({ username: "Алексей" })).username).toBe("Алексей");
    });
});
