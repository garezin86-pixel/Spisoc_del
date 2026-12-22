import { useEffect, useRef } from "react";
import { refreshAccessToken } from "../api";
import { startRealtime } from "./realtime";

// Realtime-события. Соединение пересоздаётся только при смене токена, обработчик событий можно менять свободно.
// Вся логика подключения, пауз и обновления токена — в realtime.js.
export function useWebSocket(token, onEvent) {
    const onEventRef = useRef(onEvent);
    onEventRef.current = onEvent;
    const sessionRef = useRef({ wasConnected: false });

    useEffect(() => {
        if (!token) return undefined;
        return startRealtime({
            token,
            session: sessionRef.current,
            onEvent: (event, data) => onEventRef.current(event, data),
            refreshToken: refreshAccessToken,
        });
    }, [token]);
}
