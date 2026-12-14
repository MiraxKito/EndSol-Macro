export type ThemeData = {
  font_family?: string;
  theme_name?: string;
  variables?: Record<string, string>;
  custom_css?: string;
  raw_custom_css?: string;
  raw_font_url?: string;
  font_weight?: string;
  font_style?: string;
  custom_labels?: Record<string, string>;
  custom_icons?: Record<string, string>;
  custom_macro_title?: string;
  custom_macro_version?: string;
  bg_type?: "solid" | "gradient" | "image";
  custom_bg_url?: string;
  grad1?: string;
  grad2?: string;
  grad3?: string;
};

export const DEFAULT_THEME: ThemeData = {
  theme_name: "My Palette",
  font_family: "",
  variables: {
    "--accent": "#7c5bf5",
    "--accent-dim": "#6344d4",
    "--accent-glow": "rgba(124, 91, 245, 0.15)",
    "--accent-text": "#b8a4fa",
    "--bg-root": "#09090b",
    "--bg-sidebar": "#0f0f14",
    "--bg-main": "#0d0d11",
    "--bg-card": "#15151e",
    "--bg-card-hover": "#1a1a28",
    "--bg-input": "#111119",
    "--bg-input-focus": "#18182a",
    "--success": "#22c55e",
    "--success-dim": "#16a34a",
    "--danger": "#ef4444",
    "--danger-dim": "#dc2626",
    "--warning": "#f59e0b",
    "--text-primary": "#e4e4e7",
    "--text-secondary": "#a1a1aa",
    "--text-muted": "#636370",
    "--border": "#1f1f2e",
    "--border-hover": "#2d2d44",
    "--border-accent": "rgba(124, 91, 245, 0.3)",
    "--radius-sm": "0px",
    "--radius-md": "0px",
    "--radius-lg": "0px",
    "--radius-xl": "0px",
    "--shadow-card": "0 2px 12px rgba(0, 0, 0, 0.3)",
    "--shadow-glow": "0 0 20px rgba(124, 91, 245, 0.08)",
    "--corner-color": "rgba(124, 91, 245, 1)",
    "--ambient-glow": "rgba(124, 91, 245, 0.17)",
    "--sidebar-border-width": "1px",
    "--custom-bg-img": "none",
    "--bg-size": "cover",
    "--bg-animation": "none",
  },
  custom_css: "",
  raw_custom_css: "",
  raw_font_url: "",
  font_weight: "normal",
  font_style: "normal",
  custom_labels: {},
  custom_icons: {},
  custom_macro_title: "EndSol Macro",
  // Empty = the sidebar always shows the live app version (stale custom
  // version text is force-reset by the backend on every version change).
  custom_macro_version: "",
  bg_type: "solid",
  custom_bg_url: "",
  grad1: "#7c5bf5",
  grad2: "#6344d4",
  grad3: "#a78bfa",
};
function strings(map: unknown) {
    if (!map || typeof map !== "object" || Array.isArray(map)) return {};
    return Object.fromEntries(Object.entries(map).filter((entry): entry is [string, string] =>
        typeof entry[1] === "string" && !["__proto__", "constructor", "prototype"].includes(entry[0])));
}

export function readTheme(value: unknown): ThemeData {
    if (!value || typeof value !== "object" || Array.isArray(value)) return DEFAULT_THEME;
    const source = value as ThemeData;
    const merged = { ...DEFAULT_THEME, ...strings(value) };
    return {
        ...merged,
        variables: {
            ...DEFAULT_THEME.variables,
            ...Object.fromEntries(Object.entries(strings(source.variables)).filter(([key]) => /^--[\w-]+$/.test(key))),
        },
        custom_labels: strings(source.custom_labels),
        custom_icons: strings(source.custom_icons),
    };
}

export function secureAddress(value?: string) {
    if (!value?.trim()) return "";
    try {
        const url = new URL(value.trim());
        return url.protocol === "https:" && !url.username && !url.password ? url.href : "";
    } catch { return ""; }
}

export function fontFamily(theme: ThemeData) {
    const url = secureAddress(theme.raw_font_url);
    const family = theme.font_family?.trim() || (url && new URL(url).searchParams.get("family")?.split(":")[0]) || "";
    return /^[\p{L}\d _-]{1,80}$/u.test(family) ? family : "";
}

export function themeBackground(theme: ThemeData) {
    if (theme.bg_type === "gradient") {
        const stops = [theme.grad1, theme.grad2, theme.grad3];
        if (stops.every(color => color && CSS.supports("color", color))) {
            return "linear-gradient(135deg, " + stops.join(", ") + ")";
        }
    }
    const url = theme.bg_type === "image" ? secureAddress(theme.custom_bg_url) : "";
    return url ? "url(" + JSON.stringify(url) + ")" : "";
}

// Strip anything that can load a resource or restyle controls until the
// owner explicitly accepts these parts of an imported file.
export function localPalette(source: ThemeData): ThemeData {
    const variables = { ...DEFAULT_THEME.variables };
    for (const [key, value] of Object.entries(source.variables ?? {})) {
        if (key in variables && key !== "--custom-bg-img" &&
            !/[\\/"'{};]|url\(|image-set\(/i.test(value)) variables[key] = value;
    }
    return {
        ...source, variables, custom_css: "", raw_custom_css: "", raw_font_url: "", custom_bg_url: "",
        bg_type: source.bg_type === "gradient" ? "gradient" : "solid",
    };
}
