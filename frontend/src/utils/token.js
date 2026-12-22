export function decodeToken(token) {
    try {
        const payload = token.split(".")[1];
        const base64 = payload.replace(/-/g, "+").replace(/_/g, "/");
        const padded = base64.padEnd(base64.length + (4 - (base64.length % 4)) % 4, "=");
        const bytes = Uint8Array.from(atob(padded), c => c.charCodeAt(0));
        return JSON.parse(new TextDecoder("utf-8").decode(bytes));
    } catch { return null; }
}


/** Токен просрочен или истечёт в ближайшие `skewSeconds` (запас на часы клиента и сети). Токен без `exp` — не просрочен. */
export function isTokenExpired(token, nowMs = Date.now(), skewSeconds = 10) {
    const exp = decodeToken(token)?.exp;
    return typeof exp === "number" && exp * 1000 <= nowMs + skewSeconds * 1000;
}

export function formatTokenDate(iso) {
    if (!iso) return "—";
    try {
        return new Date(iso).toLocaleString("ru-RU", {
            day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit",
        });
    } catch { return "—"; }
}
