export const isLinuxDesktop = typeof window !== "undefined" &&
    (new URLSearchParams(window.location?.search).get("desktop") ??
     new URLSearchParams(window.location?.hash?.replace(/^#\??/, "")).get("desktop")) === "linux";

export function openPanelSetting(tab: string, id?: string) {
    (window as Window & { onNavigateTab?: (tab: string) => void }).onNavigateTab?.(tab);
    if (!id) return;
    requestAnimationFrame(() => {
        const field = document.getElementById(id);
        field?.scrollIntoView({ block: "center" });
        field?.focus({ preventScroll: true });
    });
}
