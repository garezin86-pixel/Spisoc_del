import { lazyNamed } from "./utils/lazyNamed";

// Экраны, которые нужны не при первом показе, а после перехода на вкладку, грузятся отдельными чанками.
// В основной бандл остаются главная («Задачи»), общая оболочка и всё, что видно сразу.
// Самое тяжёлое уходит с основного бандла: графики recharts (панель, профиль) и qrcode (двухфакторная защита).
// loaders вынесен отдельно, чтобы тест проверял, что у каждого модуля есть нужный именованный экспорт.
export const loaders = {
    CalendarTab: () => import("./features/CalendarTab"),
    ClientsTab: () => import("./features/ClientsTab"),
    DashboardTab: () => import("./features/DashboardTab"),
    DeadlineCalendarTab: () => import("./features/DeadlineCalendarTab"),
    DealsBoard: () => import("./features/DealsBoard"),
    ForceChangePasswordScreen: () => import("./features/ForceChangePasswordScreen"),
    GroupsTab: () => import("./features/GroupsTab"),
    InvitesPanel: () => import("./features/InvitesPanel"),
    KanbanTab: () => import("./features/KanbanTab"),
    ProjectsTab: () => import("./features/ProjectsTab"),
    RegisterScreen: () => import("./features/RegisterScreen"),
    TablesTab: () => import("./features/tables/TablesTab"),
    TeamTab: () => import("./features/TeamTab"),
    TemplatesTab: () => import("./features/TemplatesTab"),
    TimelineTab: () => import("./features/TimelineTab"),
    TokensTab: () => import("./features/TokensTab"),
    TwoFactorTab: () => import("./features/TwoFactorTab"),
    UserProfilePage: () => import("./features/UserProfilePage"),
    WebhooksTab: () => import("./features/WebhooksTab"),
};

export const CalendarTab = lazyNamed(loaders.CalendarTab, "CalendarTab");
export const ClientsTab = lazyNamed(loaders.ClientsTab, "ClientsTab");
export const DashboardTab = lazyNamed(loaders.DashboardTab, "DashboardTab");
export const DeadlineCalendarTab = lazyNamed(loaders.DeadlineCalendarTab, "DeadlineCalendarTab");
export const DealsBoard = lazyNamed(loaders.DealsBoard, "DealsBoard");
export const ForceChangePasswordScreen = lazyNamed(loaders.ForceChangePasswordScreen, "ForceChangePasswordScreen");
export const GroupsTab = lazyNamed(loaders.GroupsTab, "GroupsTab");
export const InvitesPanel = lazyNamed(loaders.InvitesPanel, "InvitesPanel");
export const KanbanTab = lazyNamed(loaders.KanbanTab, "KanbanTab");
export const ProjectsTab = lazyNamed(loaders.ProjectsTab, "ProjectsTab");
export const RegisterScreen = lazyNamed(loaders.RegisterScreen, "RegisterScreen");
export const TablesTab = lazyNamed(loaders.TablesTab, "TablesTab");
export const TeamTab = lazyNamed(loaders.TeamTab, "TeamTab");
export const TemplatesTab = lazyNamed(loaders.TemplatesTab, "TemplatesTab");
export const TimelineTab = lazyNamed(loaders.TimelineTab, "TimelineTab");
export const TokensTab = lazyNamed(loaders.TokensTab, "TokensTab");
export const TwoFactorTab = lazyNamed(loaders.TwoFactorTab, "TwoFactorTab");
export const UserProfilePage = lazyNamed(loaders.UserProfilePage, "UserProfilePage");
export const WebhooksTab = lazyNamed(loaders.WebhooksTab, "WebhooksTab");
