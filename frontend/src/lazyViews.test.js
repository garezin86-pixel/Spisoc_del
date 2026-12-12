import { describe, expect, it } from "vitest";
import { loaders } from "./lazyViews.js";

// Каждый ленивый экран должен загружаться и отдавать именованный экспорт с тем же именем, что в реестре:
// опечатка в пути или имени иначе проявится только при открытии вкладки у пользователя.
describe("реестр ленивых экранов", () => {
    for (const [name, loader] of Object.entries(loaders)) {
        it(`${name}: модуль загружается и содержит компонент`, async () => {
            const module = await loader();
            expect(typeof module[name]).toBe("function");
        }, 20000);
    }

    it("в реестре все экраны, вынесенные из основного бандла", () => {
        expect(Object.keys(loaders)).toEqual(expect.arrayContaining(["DashboardTab", "UserProfilePage", "TwoFactorTab", "TablesTab", "ClientsTab"]));
    });
});
