import { useLayoutEffect } from "react";
import { fontFamily, readTheme, secureAddress, themeBackground } from "../utils/panelTheme";

export function usePanelTheme(selected: string, value: unknown) {
    const theme = readTheme(value);
    const active = selected === "custom";
    const family = active ? fontFamily(theme) : "";
    const fontUrl = active ? secureAddress(theme.raw_font_url) : "";
    const css = active ? [theme.custom_css, theme.raw_custom_css].filter(Boolean).join("\n") : "";
    const background = active ? themeBackground(theme) : "";
    const weight = theme.font_weight === "medium" ? "500" : theme.font_weight || "normal";
    const style = theme.font_style === "italic" ? "italic" : "normal";
    // The configuration is refreshed on focus and after every setting.
    // Avoid tearing down stylesheets or redrawing all controls for unrelated changes.
    const palette = active ? JSON.stringify(theme.variables) : "{}";
    useLayoutEffect(() => {
        document.body.dataset.theme = selected;
        const variables: Record<string, string> = JSON.parse(palette);
        if (active) {
            if (family) variables["--custom-font-family"] = JSON.stringify(family);
            variables["--custom-font-weight"] = weight;
            variables["--custom-font-style"] = style;
            if (background) variables["--panel-background"] = background;
        }
        const targets = [document.documentElement, document.body];
        for (const element of targets) {
            for (const [key, val] of Object.entries(variables)) element.style.setProperty(key, val);
        }
        return () => {
            for (const element of targets) {
                for (const key of Object.keys(variables)) element.style.removeProperty(key);
            }
        };
    }, [active, selected, palette, family, weight, style, background]);

    useLayoutEffect(() => {
        if (!css) return;
        const style = document.createElement("style");
        style.id = "endsol-custom-theme-css";
        style.textContent = css;
        document.head.appendChild(style);
        return () => style.remove();
    }, [css]);

    useLayoutEffect(() => {
        if (!fontUrl) return;
        const link = document.createElement("link");
        link.id = "endsol-custom-theme-font";
        link.rel = "stylesheet";
        link.referrerPolicy = "no-referrer";
        link.href = fontUrl;
        document.head.appendChild(link);
        return () => link.remove();
    }, [fontUrl]);
    return theme;
}
