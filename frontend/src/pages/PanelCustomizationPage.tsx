import { useState, useEffect, useRef } from "react";
import { useConfig } from "../contexts/ConfigContext";
import { useT } from "../i18n";
import ToggleSwitch from "../components/ToggleSwitch";
import { normalizePanelSoundVolume } from "../utils/panelSounds";
import { navItems } from "../data/navigation";
import { isLinuxDesktop } from "../utils/desktop";
import { DEFAULT_THEME, fontFamily, localPalette, readTheme, secureAddress, themeBackground, type ThemeData } from "../utils/panelTheme";
import "./PanelCustomizationPage.css";

const COLOR_META: Record<string, { label: string; hint?: string }> = {
  "--ambient-glow": { label: "Page glow" },
  "--accent": { label: "Accent (main)", hint: "Buttons, active tabs, highlights" },
  "--accent-dim": { label: "Accent (pressed / darker)", hint: "Hover & pressed states of accent elements" },
  "--accent-glow": { label: "Accent glow (soft)", hint: "Soft transparent glow, e.g. rgba(124,91,245,0.15)" },
  "--accent-text": { label: "Accent text", hint: "Text tinted with the accent color" },
  "--bg-root": { label: "Main background", hint: "Base color behind everything" },
  "--bg-sidebar": { label: "Sidebar background" },
  "--bg-main": { label: "Content area background" },
  "--bg-card": { label: "Card / panel background" },
  "--bg-card-hover": { label: "Card background (hover)" },
  "--bg-input": { label: "Input field background" },
  "--bg-input-focus": { label: "Input field background (focused)" },
  "--success": { label: "Success / online", hint: "Running indicators, success buttons" },
  "--success-dim": { label: "Success (darker)" },
  "--danger": { label: "Danger / errors" },
  "--danger-dim": { label: "Danger (darker)" },
  "--warning": { label: "Warning color" },
  "--text-primary": { label: "Primary text", hint: "Main readable text" },
  "--text-secondary": { label: "Secondary text", hint: "Descriptions and less important text" },
  "--text-muted": { label: "Muted text", hint: "Least visible text (hints, labels)" },
  "--border": { label: "Borders" },
  "--border-hover": { label: "Borders (hover)" },
  "--border-accent": { label: "Accent border (soft)", hint: "Highlighted borders, e.g. rgba(...,0.3)" },
  "--radius-sm": { label: "Corner radius: small", hint: "Inputs, small buttons (0px = sharp)" },
  "--radius-md": { label: "Corner radius: medium", hint: "Cards and panels" },
  "--radius-lg": { label: "Corner radius: large" },
  "--radius-xl": { label: "Corner radius: extra large", hint: "Popups and windows" },
  "--shadow-card": { label: "Card shadow" },
  "--shadow-glow": { label: "Accent glow shadow" },
  "--corner-color": { label: "Corner accent color", hint: "Decorative corner brackets" },
  "--sidebar-border-width": { label: "Sidebar border width" },
  "--custom-bg-img": { label: "Background image (advanced)" },
  "--bg-size": { label: "Background image size (advanced)", hint: "CSS background-size, e.g. cover" },
  "--bg-animation": { label: "Background animation (advanced)", hint: "CSS animation value" },
};

const sections = ["Colors", "Tabs", "Background", "Fonts", "Sounds", "Advanced"];
const colorGroups: { label: string; keys: string[] }[] = [
  { label: "Accent & highlights", keys: ["--accent", "--accent-dim", "--accent-glow", "--ambient-glow", "--border-accent", "--corner-color", "--shadow-glow"] },
  { label: "Backgrounds", keys: ["--bg-root", "--bg-sidebar", "--bg-main", "--bg-card", "--bg-card-hover", "--bg-input", "--bg-input-focus"] },
  { label: "Text", keys: ["--text-primary", "--text-secondary", "--text-muted", "--accent-text"] },
  { label: "Status colors", keys: ["--success", "--success-dim", "--danger", "--danger-dim", "--warning"] },
  { label: "Borders & shadows", keys: ["--border", "--border-hover", "--shadow-card", "--sidebar-border-width"] },
  { label: "Corners", keys: ["--radius-sm", "--radius-md", "--radius-lg", "--radius-xl"] },
];

function swatchHex(value: string) {
    if (/^#[0-9a-f]{6}$/i.test(value)) return value;
    const match = /^rgba?\((\d+),\s*(\d+),\s*(\d+)/i.exec(value);
    return match ? "#" + match.slice(1).map(n => Number(n).toString(16).padStart(2, "0")).join("") : "#000000";
}

function withAlpha(hex: string, previous: string) {
    const alpha = /^rgba\(.+,\s*([\d.]+)\)$/i.exec(previous)?.[1];
    if (!alpha || !hex.startsWith("#")) return hex;
    const rgb = hex.slice(1).match(/../g)?.map(n => parseInt(n, 16));
    return "rgba(" + rgb?.join(", ") + ", " + alpha + ")";
}

function Field({ value = "", label, placeholder, onEdit, color, multiline, validate, limit = 180, reset }:
    { value?: string; label: string; placeholder?: string; color?: boolean; multiline?: boolean;
      validate?: (input: string) => boolean; onEdit: (text: string) => void; limit?: number; reset?: string }) {
    const t = useT();
    const [draft, setDraft] = useState(value);
    const picker = useRef<HTMLInputElement>(null);
    const valid = !validate || validate(draft.trim());
    useEffect(() => { setDraft(value); }, [value]);
    useEffect(() => {
        const input = picker.current;
        if (!input) return;
        // The native change event fires when the picker closes, not on every drag.
        const commit = () => {
            const next = withAlpha(input.value, value);
            if (next !== value) onEdit(next);
        };
        input.addEventListener("change", commit);
        return () => input.removeEventListener("change", commit);
    }, [onEdit, value]);
    const apply = () => {
        const next = multiline ? draft : draft.trim();
        if (valid && next !== value) onEdit(next);
        else if (valid) setDraft(value);
    };
    return <div className="palette-field">
        {color && <input type="color" ref={picker} value={swatchHex(draft)}
            aria-label={t("Pick a color") + ": " + label}
            onChange={e => setDraft(withAlpha(e.currentTarget.value, value))} />}
        {multiline
            ? <textarea className="form-input" value={draft} aria-label={label} placeholder={placeholder}
                spellCheck={false} onChange={e => setDraft(e.target.value)} onBlur={apply}
                onKeyDown={e => { if (e.key === "Escape") setDraft(value); }} />
            : <input className="form-input" type="text" spellCheck={false} value={draft}
                aria-label={label} placeholder={placeholder} maxLength={limit} aria-invalid={!valid}
                onBlur={apply} onChange={e => setDraft(e.target.value)}
                onKeyDown={e => {
                    if (e.key === "Escape") setDraft(value);
                    if (e.key === "Enter") e.currentTarget.blur();
                }} />}
        {reset !== undefined && <button className="palette-reset" type="button" disabled={draft === reset && value === reset}
            aria-label={t("Reset") + ": " + label} title={t("Reset")} onClick={() => {
                setDraft(reset);
                if (value !== reset) onEdit(reset);
            }}>↺</button>}
        {!valid && <small role="alert">{t("Invalid value. The last saved value is still in use.")}</small>}
    </div>;
}

function isColor(value: string) {
    return CSS.supports("color", value) && !/var\(/i.test(value);
}

function checkStyle(name: string) {
    if (name.startsWith("--radius-") || name.endsWith("-width")) {
        return (value: string) => /^(?:0|(?:\d+\.)?\d+(?:px|rem|em|%))$/i.test(value);
    }
    if (name.startsWith("--shadow-")) return (value: string) => CSS.supports("box-shadow", value);
    return isColor;
}

function SoundVolume({ value, onSave }: { value: number; onSave: (value: number) => void }) {
    const t = useT();
    const [draft, setDraft] = useState(value);
    const input = useRef<HTMLInputElement>(null);
    useEffect(() => { setDraft(value); }, [value]);
    useEffect(() => {
        const element = input.current;
        if (!element) return;
        const commit = () => {
            const next = Number(element.value);
            if (next !== value) onSave(next);
        };
        element.addEventListener("change", commit);
        return () => element.removeEventListener("change", commit);
    }, [value, onSave]);
    return <label className="toggle-row">
        <span className="toggle-label">
            <span className="label-text">{t("Panel sound volume")}</span>
            <span className="label-desc">{t("Independent of music player volume.")}</span>
        </span>
        <input ref={input} type="range" min={0} max={100} step={1} value={draft}
            aria-label={t("Panel sound volume")} onChange={e => setDraft(Number(e.target.value))} />
        <span>{draft}%</span>
    </label>;
}

const safeUrl = (v: string) => !v || !!secureAddress(v);
type Pending = { kind: "reset" } | { kind: "import"; theme: ThemeData };
type FileResponse = { success: boolean; theme?: ThemeData; error?: string };

export default function PanelCustomizationPage({ active = true }: { active?: boolean } = {}) {
    const { config, saveConfig } = useConfig();
    const t = useT();
    const [section, setSection] = useState(sections[0]);
    const [message, setMessage] = useState("");
    const [confirm, setConfirm] = useState<Pending | null>(null);
    const [includeExternal, setIncludeExternal] = useState(false);
    const [busy, setBusy] = useState(false);
    const revision = useRef(0);
    if (!config || !active) return null;
    const theme = readTheme(config.custom_theme_data);
    const vars = theme.variables ?? {};
    const selected = config.selected_theme === "custom";

    const edit = async (change: Partial<ThemeData>, notice = "", replace = false) => {
        const id = ++revision.current;
        const next = replace ? change : { ...theme, ...change };
        setMessage("");
        try {
            await saveConfig({ ...config, selected_theme: "custom", custom_theme_data: next });
            if (id === revision.current) setMessage(notice);
        } catch {
            if (id === revision.current) setMessage(t("Failed to save theme"));
        }
    };
    const variable = (key: string) => {
        const label = t(COLOR_META[key]?.label ?? key);
        const hint = COLOR_META[key]?.hint;
        const validate = checkStyle(key);
        return <div className="palette-row" key={key}>
            <span title={hint ? t(hint) : key}>{label}<small data-no-i18n>{key}</small></span>
            <Field label={label} color={validate === isColor} validate={validate}
                value={vars[key]} reset={DEFAULT_THEME.variables?.[key]}
                onEdit={value => void edit({ variables: { ...vars, [key]: value } })} />
        </div>;
    };
    const copyPreset = () => {
        const applied = getComputedStyle(document.body);
        const colors = { ...vars };
        for (const { keys } of colorGroups) for (const key of keys) {
            const value = applied.getPropertyValue(key).trim();
            if (value) colors[key] = value;
        }
        void edit({ variables: colors }, t("Copied the current preset to My Palette."));
    };
    const file = async (mode: "export" | "import") => {
        if (busy) return;
        setBusy(true);
        setMessage("");
        try {
            const api = window.pywebview?.api;
            const result: FileResponse = mode === "import"
                ? await api?.import_theme_file?.()
                : await api?.save_theme_file?.(JSON.stringify(theme));
            if (result?.success && mode === "import" && result.theme) {
                setIncludeExternal(false);
                setConfirm({ kind: "import", theme: readTheme(result.theme) });
            } else if (result?.success && mode === "export") {
                setMessage(t("Saved to themes/endsol-theme.json in your EndSol data folder."));
            } else if (result?.error !== "No theme selected") {
                setMessage(t(result?.error || "Could not open the theme file."));
            }
        } catch { setMessage(t("Could not open the theme file.")); }
        finally { setBusy(false); }
    };

    return <main className="palette-page">
        <div className="page-header">
            <h2>{t("Panel Customization")}</h2>
            <p>{t("Changes save to My Palette. The built-in themes stay untouched.")}</p>
        </div>
        <section className="card palette-top">
            <div className="palette-title">
                <strong data-no-i18n>{theme.theme_name || t("My Palette")}</strong>
                <span>{t(selected ? "In use" : "Editing switches to My Palette")}</span>
            </div>
            <div className="palette-sample" style={{ backgroundColor: vars["--bg-sidebar"], color: vars["--text-primary"], borderColor: vars["--border"] }}>
                <span className="palette-sample-accent" style={{ background: vars["--accent"] }} />
                <span>{t("Status")}</span>
                <b style={{ color: vars["--accent-text"] }}>{t("Running")}</b>
            </div>
            {!selected && <button className="btn btn-secondary" type="button" onClick={copyPreset}>{t("Copy preset colors")}</button>}
        </section>

        <nav className="palette-nav" aria-label={t("Panel Customization")}>
            {sections.map(name => <button key={name} type="button" aria-pressed={section === name}
                onClick={() => { setSection(name); setMessage(""); }}>{t(name)}</button>)}
        </nav>

        {section === "Colors" && <div>
            {colorGroups.map(({ label, keys }, index) => <details key={label} className="card palette-group" open={index === 0}>
                <summary>{t(label)}
                    <span className="palette-chips" aria-hidden="true">
                        {keys.filter(key => checkStyle(key) === isColor).map(key =>
                            <i key={key} style={{ backgroundColor: vars[key] }} />)}
                    </span>
                </summary>
                {keys.map(variable)}
            </details>)}
        </div>}

        {section === "Tabs" && <section className="card">
            <p>{t("Leave a name or icon blank to use the original.")}</p>
            <div className="palette-tab-row"><span>{t("Tab")}</span><span>{t("Name")}</span><span>{t("Icon")}</span></div>
            {navItems.map(item => !item.id || (isLinuxDesktop && item.id === "multiinstances") ? null :
                <div className="palette-tab-row" key={item.id}>
                    <span>{t(item.label)}</span>
                    <Field value={theme.custom_labels?.[item.id]} limit={48} label={t(item.label)} placeholder={t(item.label)}
                        onEdit={text => void edit({ custom_labels: { ...theme.custom_labels, [item.id!]: text } })} />
                    <Field value={theme.custom_icons?.[item.id]} limit={12} label={t("Icon") + ": " + t(item.label)}
                        placeholder={item.icon} onEdit={text => void edit({ custom_icons: { ...theme.custom_icons, [item.id!]: text } })} />
                </div>)}
        </section>}

        {section === "Background" && <section className="card">
            <div className="palette-row">
                <label htmlFor="palette-source">{t("Background")}</label>
                <select id="palette-source" className="form-input" value={theme.bg_type}
                    onChange={e => void edit({ bg_type: e.currentTarget.value as ThemeData["bg_type"] })}>
                    <option value="solid">{t("Solid color")}</option>
                    <option value="gradient">{t("Gradient")}</option>
                    <option value="image">{t("Image URL")}</option>
                </select>
            </div>
            {theme.bg_type === "solid" && variable("--bg-main")}
            {theme.bg_type === "gradient" && (["grad1", "grad2", "grad3"] as const).map((key,i) =>
                <div key={key} className="palette-row">
                    <span>{t("Color")} {i + 1}</span>
                    <Field label={t("Color") + " " + (i + 1)} color validate={isColor} value={theme[key]} reset={DEFAULT_THEME[key]}
                        onEdit={value => void edit({ [key]: value })} />
                </div>)}
            {theme.bg_type === "image" && <>
                <div className="palette-row">
                    <span>{t("Image URL")}</span>
                    <Field label={t("Image URL")} placeholder="https://…" limit={2048} validate={safeUrl} value={theme.custom_bg_url}
                        onEdit={value => void edit({ custom_bg_url: value })} />
                </div>
                <div className="palette-row">
                    <label htmlFor="palette-size">{t("Image size")}</label>
                    <select className="form-input" id="palette-size" value={vars["--bg-size"]}
                        onChange={e => void edit({ variables: { ...vars, "--bg-size": e.currentTarget.value } })}>
                        <option value="cover">{t("Cover")}</option><option value="contain">{t("Contain")}</option>
                        <option value="auto">{t("Auto")}</option><option value="100% 100%">{t("Stretch")}</option>
                    </select>
                </div>
                <div className="palette-row">
                    <label htmlFor="palette-motion">{t("Motion")}<small>{t("Full effects only")}</small></label>
                    <select className="form-input" id="palette-motion" value={vars["--bg-animation"]}
                        onChange={e => void edit({ variables: { ...vars, "--bg-animation": e.currentTarget.value } })}>
                        <option value="none">{t("None")}</option><option value="float">{t("Float")}</option>
                        <option value="pulse">{t("Pulse")}</option><option value="slide">{t("Slide")}</option>
                    </select>
                </div>
            </>}
            <div className="palette-backdrop" style={{ backgroundColor: vars["--bg-main"], backgroundImage: themeBackground(theme),
                backgroundSize: vars["--bg-size"] }} />
        </section>}

        {section === "Fonts" && <section className="card">
            <div className="palette-row"><span>{t("Font stylesheet")}</span>
                <Field label={t("Font stylesheet")} placeholder="https://fonts.googleapis.com/css2?family=Inter" validate={safeUrl}
                    value={theme.raw_font_url} limit={2048} onEdit={value => void edit({ raw_font_url: value })} />
            </div>
            <div className="palette-row"><span>{t("Font family")}</span>
                <Field label={t("Font family")} value={theme.font_family} placeholder={fontFamily({ ...theme, font_family: "" }) || "Sarpanch"}
                    validate={value => !value || !!fontFamily({ font_family: value })} limit={80}
                    onEdit={value => void edit({ font_family: value })} />
            </div>
            <p>{t("Use an installed font or a trusted HTTPS stylesheet. Google Fonts names are detected automatically.")}</p>
            <div className="palette-row">
                <label htmlFor="palette-weight">{t("Weight")}</label>
                <select id="palette-weight" className="form-input" value={theme.font_weight === "medium" ? "500" : theme.font_weight}
                    onChange={e => void edit({ font_weight: e.currentTarget.value })}>
                    <option value="normal">{t("Normal")} (400)</option>
                    <option value="500">500</option><option value="600">600</option>
                    <option value="bold">{t("Bold")} (700)</option><option value="800">800</option><option value="900">900</option>
                </select>
            </div>
            <div className="palette-row">
                <label htmlFor="palette-style">{t("Style")}</label>
                <select id="palette-style" className="form-input" value={theme.font_style}
                    onChange={e => void edit({ font_style: e.currentTarget.value })}>
                    <option value="normal">{t("Normal")}</option>
                    <option value="italic">{t("Italic")}</option>
                </select>
            </div>
            <div className="palette-row"><span>{t("Panel title")}</span>
                <Field label={t("Panel title")} value={theme.custom_macro_title} limit={48} placeholder="EndSol Macro"
                    onEdit={value => void edit({ custom_macro_title: value })} />
            </div>
            <div className="palette-row"><span>{t("Version label")}</span>
                <Field label={t("Version label")} value={theme.custom_macro_version} limit={32} placeholder={t("Auto (app version)")}
                    onEdit={value => void edit({ custom_macro_version: value })} />
            </div>
        </section>}

        {section === "Sounds" && <section className="card">
            <h3>{t("Panel sounds")}</h3>
            <ToggleSwitch id="panel-sounds-enabled" label={t("Enable panel sounds")}
                description={t("Quiet feedback for buttons, settings and manual Start / Stop.")}
                checked={config.panel_sounds_enabled === true}
                onChange={value => void saveConfig({ ...config, panel_sounds_enabled: value })} />
            <SoundVolume value={normalizePanelSoundVolume(config.panel_sound_volume)}
                onSave={value => void saveConfig({ ...config, panel_sound_volume: value })} />
            <button type="button" className="btn btn-secondary" data-ui-sound="confirm"
                disabled={config.panel_sounds_enabled !== true}>{t("Preview sound")}</button>
        </section>}

        {section === "Advanced" && <section className="card">
            <div className="palette-row"><span>{t("Palette name")}</span>
                <Field label={t("Palette name")} value={theme.theme_name} reset="My Palette" limit={64}
                    onEdit={value => void edit({ theme_name: value || "My Palette" })} />
            </div>
            <h3>{t("Custom CSS")}</h3>
            <p>{t("Only paste CSS you trust. Press Escape before leaving the field to cancel an edit.")}</p>
            <Field multiline label={t("Custom CSS")} value={theme.custom_css} placeholder=".sidebar-item { letter-spacing: .3px; }"
                onEdit={value => void edit({ custom_css: value })} />
            {theme.raw_custom_css && <>
                <h3>{t("Legacy CSS")}</h3>
                <Field multiline label={t("Legacy CSS")} value={theme.raw_custom_css} onEdit={value => void edit({ raw_custom_css: value })} />
            </>}
        </section>}

        <div className="palette-files">
            <button type="button" className="btn" disabled={busy} onClick={() => void file("import")}>{t("Import theme")}</button>
            <button type="button" className="btn" disabled={busy} onClick={() => void file("export")}>{t("Save theme file")}</button>
            <button type="button" className="btn btn-secondary" style={{ color: "#ef4444" }} disabled={busy} onClick={() => setConfirm({ kind: "reset" })}>
                {t("Reset palette")}
            </button>
        </div>
        {confirm && <section className="card palette-confirm">
            <h3>{t(confirm.kind === "reset" ? "Restore the default palette?" : "Replace My Palette with this theme?")}</h3>
            {confirm.kind === "import" && <>
                <p data-no-i18n>{confirm.theme.theme_name || "My Palette"}</p>
                <label>
                    <input type="checkbox" checked={includeExternal} onChange={event => setIncludeExternal(event.currentTarget.checked)} />
                    {t("Also load custom CSS, remote fonts and images. Only allow this for trusted files.")}
                </label>
            </>}
            <div className="palette-files">
                <button type="button" className="btn btn-accent" onClick={() => {
                    const next = confirm.kind === "reset" ? DEFAULT_THEME
                        : includeExternal ? confirm.theme : localPalette(confirm.theme);
                    setConfirm(null);
                    void edit(next, t("My Palette is active."), true);
                }}>{t("Apply")}</button>
                <button type="button" className="btn btn-secondary" onClick={() => setConfirm(null)}>{t("Cancel")}</button>
            </div>
        </section>}
        {message && <p role="status">{message}</p>}
    </main>;
}
