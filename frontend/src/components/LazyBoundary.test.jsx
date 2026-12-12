import React from "react";
import { Writable } from "node:stream";
import { renderToPipeableStream, renderToString } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { lazyNamed } from "../utils/lazyNamed.js";
import { LazyBoundary } from "./LazyBoundary.jsx";

const withError = error => {
    const boundary = new LazyBoundary({ children: null, resetKey: "a" });
    boundary.state = LazyBoundary.getDerivedStateFromError(error);
    return boundary;
};

describe("LazyBoundary", () => {
    it("без ошибки показывает содержимое", () => {
        const html = renderToString(<LazyBoundary resetKey="a"><p>Содержимое экрана</p></LazyBoundary>);
        expect(html).toContain("Содержимое экрана");
    });

    it("устаревший чанк: подсказывает обновить страницу и даёт кнопку", () => {
        const html = renderToString(withError(new TypeError("Failed to fetch dynamically imported module: x")).render());
        expect(html).toContain("приложение обновилось");
        expect(html).toContain("Обновить страницу");
        expect(html).toContain('role="alert"');
    });

    it("другая ошибка экрана: общее сообщение вместо белого экрана", () => {
        const html = renderToString(withError(new Error("boom")).render());
        expect(html).toContain("Не удалось показать этот экран");
        expect(html).not.toContain("приложение обновилось");
    });

    it("при смене resetKey (другая вкладка) ошибка сбрасывается", () => {
        const boundary = withError(new Error("boom"));
        const setState = vi.fn();
        boundary.setState = setState;
        boundary.props = { children: null, resetKey: "b" };
        boundary.componentDidUpdate({ resetKey: "a" });
        expect(setState).toHaveBeenCalledWith({ error: null });
    });

    it("тот же resetKey ошибку не сбрасывает", () => {
        const boundary = withError(new Error("boom"));
        const setState = vi.fn();
        boundary.setState = setState;
        boundary.props = { children: null, resetKey: "a" };
        boundary.componentDidUpdate({ resetKey: "a" });
        expect(setState).not.toHaveBeenCalled();
    });
});

// Потоковый рендер. renderFirstChunk — снимок первой отдачи (ленивый экран ещё грузится, виден «Загрузка…»);
// renderAll — результат, когда все ленивые экраны догрузились.
const sinkTo = onChunk => new Writable({ write(chunk, _enc, cb) { onChunk(chunk.toString()); cb(); } });

const renderFirstChunk = element =>
    new Promise((resolve, reject) => {
        let html = "";
        const stream = renderToPipeableStream(element, {
            onShellReady: () => {
                stream.pipe(sinkTo(chunk => { html += chunk; }));
                setImmediate(() => { resolve(html); stream.abort(); });
            },
            onShellError: reject,
            onError: () => {},
        });
    });

const renderAll = element =>
    new Promise((resolve, reject) => {
        let html = "";
        const sink = sinkTo(chunk => { html += chunk; });
        sink.on("finish", () => resolve(html));
        const stream = renderToPipeableStream(element, {
            onAllReady: () => stream.pipe(sink),
            onShellError: reject,
            onError: reject,
        });
    });

describe("LazyBoundary вместе с lazyNamed", () => {
    const makeLazy = () => {
        const Screen = () => <p>Экран загружен</p>;
        return lazyNamed(() => new Promise(resolve => setTimeout(() => resolve({ Screen }), 20)), "Screen");
    };

    it("пока чанк грузится — «Загрузка…», без самого экрана", async () => {
        const Lazy = makeLazy();
        const html = await renderFirstChunk(<LazyBoundary resetKey="t"><Lazy /></LazyBoundary>);
        expect(html).toContain("Загрузка…");
        expect(html).not.toContain("<p>Экран загружен</p>");
    });

    it("после загрузки чанка показывает экран", async () => {
        const Lazy = makeLazy();
        const html = await renderAll(<LazyBoundary resetKey="t"><Lazy /></LazyBoundary>);
        expect(html).toContain("Экран загружен");
    });
});
