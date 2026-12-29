import { useContext, useEffect, useState, type ReactNode } from "react";
import { useConfig } from "../contexts/ConfigContext";
import ToggleSwitch from "../components/ToggleSwitch";
import ScheduledRejoin from "../components/ScheduledRejoin";
import { isLinuxDesktop } from "../utils/desktop";
import { useT, usePanelLang, type Lang } from "../i18n";
import { PANEL_EFFECT_QUALITIES, PanelEffectsContext, normalizePanelEffectQuality } from "../contexts/PanelEffectsContext";

import "./OtherFeaturesPage.css";

const EFFECT_QUALITY_LABELS = { auto: "Auto", full: "Full", light: "Light", static: "Static" };
const LOG_DETAIL_CATEGORIES = {
    fishing: "Fishing",
    fish_sales: "Fish sales",
    merchants: "Merchants and Jester Exchange",
    reconnect: "Roblox reconnect and camera",
} as const;

const sections = {
    system: { title: "System", note: "Diagnostics, updates and reports", icon: "M3 5h14M3 10h14M3 15h14M7 3v4m6 1v4m-5 1v4" },
    panel: { title: "Panel & media", note: "Language, effects and local media storage", icon: "M2 3h16v11H2zM7 17h6m-3-3v3" },
    game: { title: "Game & controls", note: "Roblox window, idle behavior and biome actions", icon: "M3 6h14l1 9-4-2H6l-4 2zM5 9h4m-2-2v4m6-2h1m1 2h1" },
    profiles: { title: "Profiles & backup", note: "Save a setup, switch profiles or restore defaults", icon: "M2 5h6l2 2h8v9H2zM4 3h5l2 2h5" },
} as const;
type SectionKey = keyof typeof sections;

function SectionIcon({ name }: { name: SectionKey }) {
    return <svg aria-hidden="true" width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.45" strokeLinecap="round" strokeLinejoin="round"><path d={sections[name].icon} /></svg>;
}

function SettingsSection({ name, children }: { name: SectionKey; children: ReactNode }) {
    const t = useT();
    return (
        <section className="card other-settings-section" aria-labelledby={`other-title-${name}`}>
            <header className="other-settings-heading">
                <span className="other-section-icon"><SectionIcon name={name} /></span>
                <div>
                    <h3 id={`other-title-${name}`} tabIndex={-1}>{t(sections[name].title)}</h3>
                    <p>{t(sections[name].note)}</p>
                </div>
            </header>
            {children}
        </section>
    );
}

export default function OtherFeaturesPage() {
    const { config, saveConfig, refreshConfig, error, isMacroRunning, waitForSaves } = useConfig();
    const t = useT();
    const effectQuality = useContext(PanelEffectsContext);
    const effectPreference = normalizePanelEffectQuality(config?.panel_effect_quality);
    const panelLang = usePanelLang();
    const [pendingLang, setPendingLang] = useState<Lang | null>(null);
    const [profileName, setProfileName] = useState("");
    const [profiles, setProfiles] = useState<string[]>([]);
    const [selectedProfile, setSelectedProfile] = useState("");
    const [profileMsg, setProfileMsg] = useState("");
    const [resetArmed, setResetArmed] = useState(false);
    const [logMsg, setLogMsg] = useState("");
    const [resetMsg, setResetMsg] = useState("");
    const [fullResetArmed, setFullResetArmed] = useState(false);
    const [fullResetPending, setFullResetPending] = useState(false);
    const [fullResetBusy, setFullResetBusy] = useState(false);
    const [fullResetMsg, setFullResetMsg] = useState("");
    useEffect(() => {
        let active = true;
        let timer = 0;
        const read = async () => {
            try {
                const result = await window.pywebview?.api?.get_local_reset_status?.();
                if (active && result?.success) { setFullResetPending(!!result.pending); return; }
            } catch { /* The bridge may still be starting. */ }
            if (active) timer = window.setTimeout(read, 1000);
        };
        void read();
        return () => { active = false; window.clearTimeout(timer); };
    }, []);
    const changeLocalReset = async (cancel: boolean) => {
        if (fullResetBusy || (!cancel && isMacroRunning)) return;
        setFullResetBusy(true);
        try {
            if (!cancel && !await waitForSaves()) return;
            const result = cancel
                ? await window.pywebview?.api?.cancel_local_reset?.()
                : await window.pywebview?.api?.request_local_reset?.(true);
            if (!result?.success) {
                setFullResetMsg(t(String(result?.error || "Reset failed")));
                return;
            }
            setFullResetPending(!!result.pending);
            setFullResetArmed(false);
            setFullResetMsg("");
        } catch { setFullResetMsg(t("Reset failed")); }
        finally { setFullResetBusy(false); }
    };
    const [bookCacheUnit, setBookCacheUnit] = useState<"MB" | "GB">("MB");
    const [bookCacheInput, setBookCacheInput] = useState<string | null>(null);
    const bookCacheMb = Number(config?.sol_book_media_cache_mb) || 300;
    const bookCacheFactor = bookCacheUnit === "GB" ? 1024 : 1;
    const bookCacheValue = bookCacheInput ?? String(Number((bookCacheMb / bookCacheFactor).toFixed(4)));

    const commitBookCache = () => {
        if (bookCacheInput === null) return;
        const entered = bookCacheInput.trim() ? Number(bookCacheInput) : NaN;
        setBookCacheInput(null);
        if (Number.isFinite(entered)) {
            const mb = Math.max(50, Math.min(5120, Math.round(entered * bookCacheFactor)));
            if (mb !== bookCacheMb) updateConfig("sol_book_media_cache_mb", mb);
        }
    };

    const handleResetSettings = async () => {
        if (isMacroRunning) return;
        if (!resetArmed) { setResetArmed(true); setTimeout(() => setResetArmed(false), 5000); return; }
        setResetArmed(false);
        try {
            if (!await waitForSaves()) return;
            const res = await window.pywebview?.api?.reset_config_to_defaults?.();
            if (res?.success) {
                window.dispatchEvent(new Event("endsol:replace-profile"));
                await refreshConfig();
                setResetMsg(t("All settings were reset to defaults"));
            } else {
                setResetMsg(t(String(res?.reason || res?.error || "Reset failed")));
            }
        } catch { setResetMsg(t("Reset failed")); }
    };

    const refreshProfiles = () => {
        // Every page stays mounted for the whole app lifetime, so this effect
        // runs ONCE at startup - often before the pywebview bridge exists.
        // Retry until the backend is reachable instead of failing silently
        // (saved profiles looked "lost" after every panel restart).
        let attempts = 0;
        const tryFetch = () => {
            const api = (window as any).pywebview?.api;
            if (!api || typeof api.list_config_profiles !== "function") {
                if (attempts++ < 60) window.setTimeout(tryFetch, 500);
                return;
            }
            api.list_config_profiles().then((r: any) => {
                if (r?.success) {
                    setProfiles(r.profiles || []);
                    setSelectedProfile((prev) => (prev && (r.profiles || []).includes(prev) ? prev : ""));
                } else if (r?.error) {
                    setProfileMsg(r.error);
                }
            }).catch(() => { /* retried on the next save/load/delete */ });
        };
        tryFetch();
    };
    useEffect(() => { refreshProfiles(); }, []);

    if (error) return <div style={{ padding: "20px", color: "red" }}>Error: {error}</div>;
    if (!config) return <div style={{ padding: "20px" }}>Loading...</div>;

    const updateConfig = (key: string, value: any) => {
        return saveConfig({ ...config, [key]: value });
    };

    const handleSaveProfile = async () => {
        const name = profileName.trim();
        if (!name) { setProfileMsg(t("Enter a profile name first")); return; }
        if (!await waitForSaves()) return;
        const res = await window.pywebview?.api?.save_config_profile?.(name);
        setProfileMsg(res?.success ? t("Profile saved") + ": " + res.name : (res?.error || t("Failed to save profile")));
        if (res?.success) {
            setProfileName("");
            setSelectedProfile(res.name);
            refreshProfiles();
        }
    };
    const handleLoadProfile = async (name: string) => {
        if (!name || isMacroRunning) return;
        try {
            if (!await waitForSaves()) return;
            const res = await window.pywebview?.api?.load_config_profile?.(name);
            if (res?.success) {
                window.dispatchEvent(new Event("endsol:replace-profile"));
                await refreshConfig();
            }
            setProfileMsg(res?.success ? t("Profile loaded") + ": " + res.name : t(res?.error || "Failed to load profile"));
        } catch { setProfileMsg(t("Failed to load profile")); }
    };
    const handleDeleteProfile = async (name: string) => {
        if (!name) return;
        const res = await window.pywebview?.api?.delete_config_profile?.(name);
        if (res?.success) {
            setProfileMsg(t("Profile deleted") + ": " + name);
            setSelectedProfile("");
            refreshProfiles();
        } else {
            setProfileMsg(res?.error || t("Failed to delete profile"));
        }
    };
    const handleClearLogs = async () => {
        const res = await window.pywebview?.api?.clear_logs?.();
        setLogMsg(res?.success ? t("Logs cleared") : (res?.error || t("Failed to clear logs")));
    };

    // Language switch. Custom tab labels (panel customization) take priority
    // over translated defaults, so they must be reset on language change -
    // with the user's confirmation when any custom label exists.
    const changeLanguage = (lang: Lang) => {
        if (lang === panelLang) return;
        const customTheme: any = (config as any).custom_theme_data || {};
        const labels = customTheme.custom_labels || {};
        const hasCustom = Object.values(labels).some(v => v && String(v).trim());
        if (hasCustom) {
            setPendingLang(lang);
        } else {
            updateConfig("panel_language", lang);
        }
    };

    const confirmLanguageChange = () => {
        if (!pendingLang) return;
        const customTheme: any = (config as any).custom_theme_data || {};
        saveConfig({
            ...config,
            panel_language: pendingLang,
            custom_theme_data: { ...customTheme, custom_labels: {} },
        });
        setPendingLang(null);
    };


    return (
        <div className="other-settings">
            <div className="page-header">
                <h2>{t("Other Features")}</h2>
                <p>{t("Choose a section or scroll to its settings.")}</p>
            </div>
            <nav className="other-settings-nav" aria-label={t("Settings sections")}>
                {(Object.keys(sections) as SectionKey[]).map(name => (
                    <button key={name} type="button" onClick={() => {
                        const heading = document.getElementById(`other-title-${name}`);
                        heading?.focus({ preventScroll: true });
                        heading?.closest("section")?.scrollIntoView({ block: "start" });
                    }}><SectionIcon name={name} />{t(sections[name].title)}</button>
                ))}
            </nav>
            <SettingsSection name="system">
                <h4 className="other-settings-group">{t("Diagnostics")}</h4>
                <ToggleSwitch
                    id="detailed-logs"
                    label={t("Detailed logs")}
                    description={t("Choose what to record in detail. Basic events and errors are always logged.")}
                    checked={config.detailed_logs === true}
                    onChange={(val) => updateConfig("detailed_logs", val)}
                />
                {config.detailed_logs === true && (
                    <fieldset className="detail-log-categories">
                        <legend>{t("Detailed log categories")}</legend>
                        {Object.entries(LOG_DETAIL_CATEGORIES).map(([key, label]) => {
                            const excluded: string[] = Array.isArray(config.detailed_logs_excluded) ? config.detailed_logs_excluded : [];
                            return <label key={key}>
                                <input type="checkbox" checked={!excluded.includes(key)} onChange={(event) => {
                                    const next = new Set(excluded);
                                    if (event.currentTarget.checked) next.delete(key);
                                    else next.add(key);
                                    updateConfig("detailed_logs_excluded", [...next]);
                                }} />
                                {t(label)}
                            </label>;
                        })}
                    </fieldset>
                )}
                <div className="setting-row other-setting-line">
                    <div>
                        <div style={{ fontWeight: 600, color: 'var(--text-bright)' }}>Open AppData Folder</div>
                        <div style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>Opens the folder where logs, config, and macro data are stored</div>
                    </div>
                    <button
                        className="btn primary"
                        onClick={() => window.pywebview?.api?.open_appdata()}

                    >
                        Open Folder
                    </button>
                </div>
                <div className="setting-row other-setting-line">
                    <div>
                        <div style={{ fontWeight: 600, color: 'var(--text-bright)' }}>{t("Clear Logs")}</div>
                        <div style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>{t("Archives and truncates the macro and error logs")}</div>
                    </div>
                    <button
                        className="btn primary"
                        onClick={handleClearLogs}
                        style={{ padding: '8px 18px', cursor: 'pointer', fontWeight: 600 }}
                    >
                        {t("Clear")}
                    </button>
                </div>
                {logMsg && <p className="other-settings-message" role="status">{logMsg}</p>}
                <h4 className="other-settings-group">{t("Updates & reports")}</h4>
                {!isLinuxDesktop && <ToggleSwitch
                    label="Auto Update (Startup)"
                    description="Automatically check for, download and install new releases on startup (EXE builds only). When OFF, the panel still checks on startup and shows an update notice on the Notice page."
                    checked={config.auto_update_enabled === true}
                    onChange={(val) => updateConfig("auto_update_enabled", val)}
                />}

                <ToggleSwitch
                    label="Auto Update Biome/Aura Data"
                    description="Automatically fetch latest biome/aura data from remote sources on startup"
                    checked={config.auto_update_biome_aura_data !== false}
                    onChange={(val) => updateConfig("auto_update_biome_aura_data", val)}
                />
                <ToggleSwitch
                    label={t("Daily stats webhook (totals for the day, resets at 00:00 UTC)")}
                    description={t("Send the day’s totals to Discord after the midnight UTC reset. Counts survive restarts.")}
                    checked={config.daily_stats_webhook || false}
                    onChange={(val) => updateConfig("daily_stats_webhook", val)}
                />
                <ToggleSwitch
                    label={t("EndSol Activity quota")}
                    description={t("Send a quota signal every 5 minutes to the first enabled Discord webhook. Put your Activity channel first. Takes effect on the next macro start.")}
                    checked={config.activity_quota_webhook === true}
                    onChange={(val) => updateConfig("activity_quota_webhook", val)}
                />
            </SettingsSection>

            <SettingsSection name="panel">
                <div className="setting-row other-setting-line">
                    <div>
                        <div style={{ fontWeight: 600, color: 'var(--text-bright)' }}>{t("Language")}</div>
                        <div style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>{t("Panel interface language")}</div>
                    </div>
                    <select
                        className="form-input"
                        aria-label={t("Language")}
                        value={panelLang}
                        onChange={(e) => changeLanguage(e.target.value as Lang)}
                        style={{ padding: '8px 12px', cursor: 'pointer', backgroundColor: 'var(--bg-card)', color: 'var(--text)', border: '1px solid var(--border)', width: 'auto' }}
                    >
                        <option value="en">{t("English")}</option>
                        <option value="ru">{t("Russian")}</option>
                    </select>
                </div>
                {!isLinuxDesktop && <ToggleSwitch
                    id="panel-gpu-acceleration"
                    label={t("Panel GPU acceleration")}
                    description={t("Lets WebView2 use hardware acceleration. Choose the preferred GPU in Windows Graphics settings. Restart the macro after changing this option.")}
                    checked={config.webview_gpu_acceleration === true}
                    onChange={(val) => updateConfig("webview_gpu_acceleration", val)}
                />}

                <div className="setting-row other-setting-line">
                    <div>
                        <label htmlFor="panel-effect-quality" style={{ fontWeight: 600, color: "var(--text-bright)" }}>{t("Panel effect quality")}</label>
                        <div style={{ fontSize: "0.85rem", color: "var(--text-muted)" }}>
                            {t("Auto reduces effects when the panel struggles. Light cuts the animation load. Static keeps the theme artwork still.")}
                        </div>
                        {effectPreference === "auto" && <div className="form-hint">{t("Active effect quality")} · {t(EFFECT_QUALITY_LABELS[effectQuality])}</div>}
                    </div>
                    <select id="panel-effect-quality" className="form-input" style={{ width: "auto" }} value={effectPreference}
                        onChange={e => updateConfig("panel_effect_quality", e.currentTarget.value)}>
                        {PANEL_EFFECT_QUALITIES.map(quality => <option key={quality} value={quality}>{t(EFFECT_QUALITY_LABELS[quality])}</option>)}
                    </select>
                </div>
                <ToggleSwitch
                    label="GLITCHED visual effect on macro UI when GLITCHED biome is found (to look cool ofc)"
                    description={<span style={{ color: "red", fontWeight: "bold" }}>ONLY USE THIS IF YOU ARE NON PHOTOSENSITIVE</span>}
                    checked={config.enable_glitch_effect || false}
                    onChange={(val) => updateConfig("enable_glitch_effect", val)}
                />
                <div className="setting-row other-setting-line">
                    <div>
                        <label htmlFor="sol-book-cache-limit" style={{ fontWeight: 600, color: "var(--text-bright)" }}>{t("Sol's Book media cache limit")}</label>
                        <div style={{ fontSize: "0.85rem", color: "var(--text-muted)" }}>{t("50 MB to 5 GB. The oldest cached media are removed first.")}</div>
                    </div>
                    <div style={{ display: "flex", gap: 6 }}>
                        <input id="sol-book-cache-limit" className="form-input" type="number" step="any" min={50 / bookCacheFactor} max={5120 / bookCacheFactor}
                            style={{ width: 106 }} value={bookCacheValue}
                            onChange={e => setBookCacheInput(e.currentTarget.value)}
                            onBlur={commitBookCache}
                            onKeyDown={e => { if (e.key === "Enter") e.currentTarget.blur(); }} />
                        <select className="form-input" aria-label={t("Cache size unit")} style={{ width: "auto" }} value={bookCacheUnit}
                            onChange={e => { setBookCacheInput(null); setBookCacheUnit(e.currentTarget.value as "MB" | "GB"); }}>
                            <option value="MB">MB</option>
                            <option value="GB">GB</option>
                        </select>
                    </div>
                </div>
            </SettingsSection>

            <SettingsSection name="game">
                <h4 className="other-settings-group">{t("Window & input")}</h4>
                <ToggleSwitch
                    label="Make Roblox instance on fullscreen"
                    description="On uses fullscreen. Off uses a maximized window. Apply a calibration that matches your choice."
                    checked={config.auto_roblox_fullscreen || false}
                    onChange={(val) => updateConfig("auto_roblox_fullscreen", val)}
                />

                <ToggleSwitch
                    label={t("Minimum Roblox graphics on reconnect")}
                    description={t("After Roblox rejoins, use Settings to set Graphics Quality to 1. Skips if the controls cannot be verified.")}
                    checked={config.min_graphics_on_reconnect === true}
                    onChange={(val) => updateConfig("min_graphics_on_reconnect", val)}
                />

                {!isLinuxDesktop && <ToggleSwitch
                    label={t("Zoom out after rejoining")}
                    description={t("After Roblox rejoins, scroll out three steps if the game view under the cursor is clear. EndSol does not move your cursor or turn the camera.")}
                    checked={config.zoom_out_on_reconnect !== false}
                    onChange={(val) => updateConfig("zoom_out_on_reconnect", val)}
                />}

                <ToggleSwitch
                    label="AZERTY Keyboard Mode (experimental)"
                    description={t("Paste text instead of typing it on an AZERTY keyboard.")}
                    checked={config.azerty_mode || false}
                    onChange={(val) => updateConfig("azerty_mode", val)}
                />
                <ScheduledRejoin />
                <h4 className="other-settings-group">{t("Idle & Anti-AFK")}</h4>
                <ToggleSwitch
                    label="Anti-AFK"
                    description="Prevents Roblox disconnection even when Roblox isn't focused"
                    checked={config.anti_afk || false}
                    onChange={(val) => updateConfig("anti_afk", val)}
                />

                {config.anti_afk && (
                <div className="setting-row" style={{ padding: '0 20px 20px 20px', display: 'flex', alignItems: 'center', gap: '15px' }}>
                    <span style={{ fontSize: '0.9rem', color: 'var(--text-muted)' }}>Usage Duration (minutes):</span>
                    <input
                        type="number"
                        className="form-input"
                        style={{ width: '80px', textAlign: 'center' }}
                        value={config.anti_afk_interval || "5"}
                        min="1"
                        max="20"
                        onChange={(e) => updateConfig("anti_afk_interval", e.target.value)}
                    />
                </div>
                )}
                <ToggleSwitch
                    label="Auto-Start Macro After Inactivity"
                    description={`Automatically start only the safe Idle Mode cycle after ${config.auto_start_idle_minutes || 15} min of user inactivity. Requires the EndSol app and Roblox to already be running; it does not rejoin or start Roblox.`}
                    checked={config.auto_start_on_idle || false}
                    onChange={async (val) => {
                        try {
                            await updateConfig("auto_start_on_idle", val);
                            if (window.pywebview?.api?.toggle_idle_monitor) {
                                await window.pywebview.api.toggle_idle_monitor(val);
                            }
                        } catch (e) {
                            console.error("Failed to toggle idle monitor:", e);
                        }
                    }}
                />

                {config.auto_start_on_idle && (
                    <div style={{ display: "flex", alignItems: "center", gap: "12px", padding: "8px 16px" }}>
                        <label style={{ color: "var(--text-secondary)", fontSize: "13px", whiteSpace: "nowrap" }}>
                            Idle timeout (minutes):
                        </label>
                        <input
                            className="form-input"
                            type="number"
                            min="1"
                            max="1440"
                            style={{ width: "80px", padding: "6px 10px" }}
                            value={config.auto_start_idle_minutes || 15}
                            onChange={(e) => updateConfig("auto_start_idle_minutes", parseInt(e.target.value) || 15)}
                        />
                    </div>
                )}

                <ToggleSwitch
                    id="idle-mode" label="Enable Idle Mode"
                    description="Pause scheduled game actions. Biome and aura detection, Anti-AFK, Auto Reconnect and manual commands stay available."
                    checked={config.enable_idle_mode || false}
                    onChange={(val) => updateConfig("enable_idle_mode", val)}
                />
                {!isLinuxDesktop && config.enable_idle_mode && <ToggleSwitch
                    label="Wait for a pause before Anti-AFK switches windows"
                    description="In Idle Mode, Anti-AFK waits while you type or move the mouse in another window."
                    checked={!!config.idle_anti_afk_respect_input}
                    onChange={(val) => updateConfig("idle_anti_afk_respect_input", val)}
                />}
                <h4 className="other-settings-group">{t("Rare Biome Actions")}</h4>
                <ToggleSwitch
                    label="Enable buff when Glitched/Dreamspace"
                    description="ONLY use this feature when you have your buffs DISABLED while hunting for Glitched/Dreamspace"
                    checked={config.enable_buff_glitched || false}
                    onChange={(val) => updateConfig("enable_buff_glitched", val)}
                />

                <ToggleSwitch
                    label="Reset character when there's a rare biome"
                    description="Reset character to Sol's Main Island during GLITCHED/DREAMSPACE/CYBERSPACE"
                    checked={config.reset_on_rare || false}
                    onChange={(val) => updateConfig("reset_on_rare", val)}
                />

                <ToggleSwitch
                    label="Teleport back to Limbo when rare biome ends"
                    description="Return to limbo automatically when rare biome ended"
                    checked={config.teleport_back_to_limbo || false}
                    onChange={(val) => updateConfig("teleport_back_to_limbo", val)}
                />
            </SettingsSection>

            <SettingsSection name="profiles">
                {isMacroRunning && <p className="other-settings-message">{t("Stop the macro before loading or resetting settings.")}</p>}
                <div className="setting-row" style={{ padding: '15px 20px', borderBottom: '1px solid var(--border)' }}>
                    <div style={{ marginBottom: 10 }}>
                        <div style={{ fontWeight: 600, color: 'var(--text-bright)' }}>{t("Config Profiles")}</div>
                        <div style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>{t("Local profiles can change webhook destinations. Import Config keeps your webhook URLs. Neither changes Remote Control access.")}</div>
                    </div>
                    <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
                        <input
                            className="form-input"
                            aria-label={t("Profile name")}
                            placeholder={t("Profile name")}
                            value={profileName}
                            onChange={(e) => setProfileName(e.target.value)}
                            style={{ width: 180, backgroundColor: 'var(--bg-card)', color: 'var(--text)', border: '1px solid var(--border)' }}
                        />
                        <button className="btn primary"onClick={handleSaveProfile} style={{ padding: '8px 16px', cursor: 'pointer' }}>
                            {t("Save profile")}
                        </button>
                    </div>
                    {profiles.length > 0 && (
                        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 10, alignItems: 'center' }}>
                            <select
                                aria-label={t("Select a profile:")}
                                value={selectedProfile}
                                onChange={(e) => setSelectedProfile(e.target.value)}
                                style={{
                                    width: 200, padding: '7px 10px', cursor: 'pointer', fontFamily: 'inherit', fontSize: '0.9rem',
                                    backgroundColor: 'var(--bg-card)', color: 'var(--text)', border: '1px solid var(--border)', borderRadius: 0,
                                }}
                            >
                                <option value="">{t("Select a profile…")}</option>
                                {profiles.map((name) => (
                                    <option key={name} value={name}>{name}</option>
                                ))}
                            </select>
                            <button
                                className="btn"
                                disabled={!selectedProfile || isMacroRunning}
                                onClick={() => handleLoadProfile(selectedProfile)}
                                style={{ padding: '8px 16px', cursor: selectedProfile && !isMacroRunning ? 'pointer' : 'default', opacity: selectedProfile && !isMacroRunning ? 1 : 0.5 }}
                            >
                                {t("Load")}
                            </button>
                            <button
                                className="btn"
                                disabled={!selectedProfile}
                                onClick={() => handleDeleteProfile(selectedProfile)}
                                style={{ padding: '8px 16px', cursor: selectedProfile ? 'pointer' : 'default', opacity: selectedProfile ? 1 : 0.5, color: '#f87171' }}
                            >
                                {t("Delete")}
                            </button>
                        </div>
                    )}
                    {profileMsg && <div role="status" style={{ marginTop: 8, fontSize: '0.85rem', color: 'var(--text-muted)' }}>{profileMsg}</div>}
                </div>
                <h4 className="other-settings-group">{t("Restore defaults")}</h4>
                <div className="setting-row other-setting-line">
                    <div>
                        <div style={{ fontWeight: 600, color: 'var(--text-bright)' }}>{t("Reset All Settings")}</div>
                        <div style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>{t("Resets every setting of the active config to defaults. Webhooks and the bot token are kept; a backup of the old config is saved.")}</div>
                    </div>
                    <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 6 }}>
                        <button
                            className="btn"
                            disabled={isMacroRunning} onClick={handleResetSettings}
                            style={{
                                padding: '8px 18px', cursor: 'pointer', fontWeight: 600,
                                backgroundColor: resetArmed ? 'rgba(239, 68, 68, 0.2)' : 'transparent',
                                color: '#f87171',
                                border: '1px solid var(--border)',
                            }}
                        >
                            {resetArmed ? t("Click again to confirm") : t("Reset settings")}
                        </button>
                        {resetMsg && <div style={{ fontSize: '0.85rem', color: 'var(--text-muted)', maxWidth: 420, textAlign: 'right' }}>{resetMsg}</div>}
                    </div>
                </div>
                <div className="setting-row other-setting-line">
                    <div>
                        <div style={{ fontWeight: 600, color: "var(--text-bright)" }}>{t("Full Local Data Reset")}</div>
                        <div className="other-settings-message" style={{padding:0}}>{t("Deletes all local EndSol data, including settings, saved accounts, profiles, calibrations, logs and caches. No backup is kept.")}</div>
                    </div>
                    {fullResetPending ? <div className="other-full-reset">
                        <p role="status">{t("Full reset scheduled. Close and reopen EndSol to complete it.")}</p>
                        <button className="btn btn-secondary" type="button" disabled={fullResetBusy} onClick={() => void changeLocalReset(true)}>{t("Cancel scheduled reset")}</button>
                    </div> : fullResetArmed ? <div className="other-full-reset" role="group" aria-label={t("Delete all local data?")}
                        onKeyDown={e => { if (e.key === "Escape" && !fullResetBusy) setFullResetArmed(false); }}>
                        <strong>{t("Delete all local data?")}</strong>
                        <p>{t("This cannot be undone. EndSol will start fresh the next time it opens.")}</p>
                        <div>
                            <button className="btn btn-secondary" type="button" autoFocus disabled={fullResetBusy} onClick={() => setFullResetArmed(false)}>{t("Cancel")}</button>
                            <button className="btn btn-stop" type="button" disabled={isMacroRunning || fullResetBusy} onClick={() => void changeLocalReset(false)}>{t("Delete on next launch")}</button>
                        </div>
                    </div> : <button className="btn btn-stop" type="button" disabled={isMacroRunning || fullResetBusy} onClick={() => setFullResetArmed(true)}>{t("Reset local folder")}</button>}
                    {fullResetMsg && <p role="status" className="other-settings-message">{fullResetMsg}</p>}
                </div>
            </SettingsSection>

            {pendingLang && (
                <div className="biome-confirm-overlay" onClick={() => setPendingLang(null)}>
                    <div
                        className="biome-confirm-modal"
                        style={{ borderRadius: 0, maxWidth: 460, textAlign: "center" }}
                        onClick={(e) => e.stopPropagation()}
                    >
                        <div className="biome-confirm-icon">🌐</div>
                        <h3 className="biome-confirm-title">{t("Change language?")}</h3>
                        <p style={{ color: "var(--text-muted, #999)", margin: "0 0 18px", lineHeight: 1.6 }}>
                            {t("Switching the language resets your custom tab names (panel customization), because custom labels take priority over translated defaults.")}
                        </p>
                        <div style={{ display: "flex", gap: 10, justifyContent: "center" }}>
                            <button className="btn btn-secondary" onClick={() => setPendingLang(null)}>{t("Cancel")}</button>
                            <button className="btn btn-stop" onClick={confirmLanguageChange}>{t("Switch language")}</button>
                        </div>
                    </div>
                </div>
            )}
        </div>
    );
}
