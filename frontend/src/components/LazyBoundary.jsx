import React, { Suspense } from "react";
import { isChunkLoadError } from "../utils/lazyNamed";

// Граница для лениво загружаемых экранов: пока чанк грузится — «Загрузка…», если не загрузился или экран упал —
// понятное сообщение вместо белого экрана (в приложении раньше не было ни одной границы ошибок).
// resetKey: при смене (например, вкладки) сообщение об ошибке сбрасывается, и пользователь может уйти на другую вкладку.
export class LazyBoundary extends React.Component {
    constructor(props) {
        super(props);
        this.state = { error: null };
    }

    static getDerivedStateFromError(error) {
        return { error };
    }

    componentDidCatch(error, info) {
        console.error("Ошибка экрана:", error, info?.componentStack);
    }

    componentDidUpdate(prevProps) {
        if (this.state.error && prevProps.resetKey !== this.props.resetKey) this.setState({ error: null });
    }

    render() {
        const { error } = this.state;
        if (error) {
            const stale = isChunkLoadError(error);
            return (
                <div className="empty-state" role="alert">
                    <div className="empty-icon">⚠️</div>
                    {stale
                        ? "Не удалось загрузить экран: возможно, приложение обновилось. Обновите страницу."
                        : "Не удалось показать этот экран."}
                    <div style={{ marginTop: 12 }}>
                        <button type="button" className="btn btn-ghost" onClick={() => window.location.reload()}>
                            Обновить страницу
                        </button>
                    </div>
                </div>
            );
        }
        return (
            <Suspense
                fallback={
                    <div className="empty-state" role="status" aria-live="polite">
                        <div className="empty-icon">⏳</div>Загрузка…
                    </div>
                }
            >
                {this.props.children}
            </Suspense>
        );
    }
}
