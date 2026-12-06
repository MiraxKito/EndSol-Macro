import { useContext, useEffect, useState } from "react";
import { useConfig } from "../contexts/ConfigContext";
import ToggleSwitch from "../components/ToggleSwitch";
import { useT, usePanelLang, type Lang } from "../i18n";
import { PANEL_EFFECT_QUALITIES, PanelEffectsContext, normalizePanelEffectQuality } from "../contexts/PanelEffectsContext";

const EFFECT_QUALITY_LABELS = { auto: "Auto", full: "Full", light: "Light", static: "Static" };

export default function OtherFeaturesPage() {
    const { config, saveConfig, error } = useConfig();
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
    const [resetMsg, setResetMsg] = useState("");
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
        if (!resetArmed) { setResetArmed(true); setTimeout(() => setResetArmed(false), 5000); return; }
        setResetArmed(false);
        const res = await window.pywebview?.api?.reset_config_to_defaults?.();
        if (res?.success) {
            setResetMsg(res.message || t("All settings were reset to defaults"));
            // The panel caches the whole config object — reload it so every
            // page reflects the defaults immediately.
            setTimeout(() => { try { window.location.reload(); } catch { /* ignore */ } }, 1500);
        } else {
            setResetMsg(res?.reason || res?.error || t("Reset failed"));
        }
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
        saveConfig({ ...config, [key]: value });
    };

    const handleSaveProfile = async () => {
        const name = profileName.trim();
        if (!name) { setProfileMsg(t("Enter a profile name first")); return; }
        const res = await window.pywebview?.api?.save_config_profile?.(name);
        setProfileMsg(res?.success ? t("Profile saved") + ": " + res.name : (res?.error || t("Failed to save profile")));
        if (res?.success) {
            setProfileName("");
            setSelectedProfile(res.name);
            refreshProfiles();
        }
    };
    const handleLoadProfile = async (name: string) => {
        if (!name) return;
        const res = await window.pywebview?.api?.load_config_profile?.(name);
        setProfileMsg(res?.success ? t("Profile loaded") + ": " + res.name : (res?.error || t("Failed to load profile")));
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
        setProfileMsg(res?.success ? t("Logs cleared") : (res?.error || t("Failed to clear logs")));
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
        <>
            <div className="page-header">
                <h2>{t("Other Features")}</h2>
                <p>{t("Additional macro capabilities and experimental options")}</p>
            </div>

            <div className="card">
                <div className="card-header">
                    <div className="card-icon">⚡</div>
                    <div>
                        <h3>Rare Biome Actions</h3>
                        <p>Actions to take when a rare biome is detected</p>
                    </div>
                </div>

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
            </div>

            <div className="card">
                <div className="card-header">
                    <div className="card-icon">🛠️</div>
                    <div>
                        <h3>System Settings</h3>
                        <p>Application-wide preferences</p>
                    </div>
                </div>

                <div className="setting-row" style={{ padding: '15px 20px', borderBottom: '1px solid var(--border)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <div>
                        <div style={{ fontWeight: 600, color: 'var(--text-bright)' }}>{t("Language")}</div>
                        <div style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>{t("Panel interface language")}</div>
                    </div>
                    <select
                        className="form-input"
                        value={panelLang}
                        onChange={(e) => changeLanguage(e.target.value as Lang)}
                        style={{ padding: '8px 12px', cursor: 'pointer', backgroundColor: 'var(--bg-card)', color: 'var(--text)', border: '1px solid var(--border)', width: 'auto' }}
                    >
                        <option value="en">{t("English")}</option>
                        <option value="ru">{t("Russian")}</option>
                    </select>
                </div>

                <div className="setting-row" style={{ padding: '15px 20px', borderBottom: '1px solid var(--border)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <div>
                        <div style={{ fontWeight: 600, color: 'var(--text-bright)' }}>Open AppData Folder</div>
                        <div style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>Opens the folder where logs, config, and macro data are stored</div>
                    </div>
                    <button 
                        className="btn primary" 
                        onClick={() => window.pywebview?.api?.open_appdata()}
                        style={{ padding: '8px 16px', borderRadius: '4px', cursor: 'pointer', backgroundColor: 'var(--primary)', color: 'white', border: 'none', fontWeight: 600 }}
                    >
                        Open Folder
                    </button>
                </div>

                <ToggleSwitch
                    id="panel-gpu-acceleration"
                    label={t("Panel GPU acceleration")}
                    description={t("Lets WebView2 use hardware acceleration. Choose the preferred GPU in Windows Graphics settings. Restart the macro after changing this option.")}
                    checked={config.webview_gpu_acceleration === true}
                    onChange={(val) => updateConfig("webview_gpu_acceleration", val)}
                />

                <div className="setting-row" style={{ padding: "15px 20px", borderBottom: "1px solid var(--border)", display: "flex", flexWrap: "wrap", gap: 12, justifyContent: "space-between", alignItems: "center" }}>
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

                <div className="setting-row" style={{ padding: "15px 20px", borderBottom: "1px solid var(--border)", display: "flex", flexWrap: "wrap", gap: 12, justifyContent: "space-between", alignItems: "center" }}>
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

                <ToggleSwitch
                    label={t("Daily stats webhook (totals for the day, resets at 00:00 UTC)")}
                    description={t("Sends one Discord message per day right after the 00:00 UTC reset with that day's totals (auras, biomes, Memory Match pairs, fish, macro runtime). Data is kept in %LOCALAPPDATA%\\EndSolMacro\\daily_stats.json and survives restarts.")}
                    checked={config.daily_stats_webhook || false}
                    onChange={(val) => updateConfig("daily_stats_webhook", val)}
                />

                <div className="setting-row" style={{ padding: '15px 20px', borderBottom: '1px solid var(--border)' }}>
                    <div style={{ marginBottom: 10 }}>
                        <div style={{ fontWeight: 600, color: 'var(--text-bright)' }}>{t("Config Profiles")}</div>
                        <div style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>{t("Save the current settings under a name and switch between sets (e.g. Biome farming / Eden run)")}</div>
                    </div>
                    <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
                        <input
                            className="form-input"
                            placeholder={t("Profile name")}
                            value={profileName}
                            onChange={(e) => setProfileName(e.target.value)}
                            style={{ width: 180, backgroundColor: 'var(--bg-card)', color: 'var(--text)', border: '1px solid var(--border)' }}
                        />
                        <button className="btn primary" onClick={handleSaveProfile} style={{ padding: '8px 16px', cursor: 'pointer' }}>
                            {t("Save profile")}
                        </button>
                    </div>
                    {profiles.length > 0 && (
                        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 10, alignItems: 'center' }}>
                            <select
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
                                disabled={!selectedProfile}
                                onClick={() => handleLoadProfile(selectedProfile)}
                                style={{ padding: '8px 16px', cursor: selectedProfile ? 'pointer' : 'default', opacity: selectedProfile ? 1 : 0.5 }}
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
                    {profileMsg && <div style={{ marginTop: 8, fontSize: '0.85rem', color: 'var(--text-muted)' }}>{profileMsg}</div>}
                </div>

                <div className="setting-row" style={{ padding: '15px 20px', borderBottom: '1px solid var(--border)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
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

                <div className="setting-row" style={{ padding: '15px 20px', borderBottom: '1px solid var(--border)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <div>
                        <div style={{ fontWeight: 600, color: 'var(--text-bright)' }}>{t("Reset All Settings")}</div>
                        <div style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>{t("Resets every setting of the active config to defaults. Webhooks and the bot token are kept; a backup of the old config is saved. The panel reloads after the reset.")}</div>
                    </div>
                    <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 6 }}>
                        <button
                            className="btn"
                            onClick={handleResetSettings}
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

                <ToggleSwitch
                    label="GLITCHED visual effect on macro UI when GLITCHED biome is found (to look cool ofc)"
                    description={<span style={{ color: "red", fontWeight: "bold" }}>ONLY USE THIS IF YOU ARE NON PHOTOSENSITIVE</span>}
                    checked={config.enable_glitch_effect || false}
                    onChange={(val) => updateConfig("enable_glitch_effect", val)}
                />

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
                    label="Auto Update (Startup)"
                    description="Automatically check for, download and install new releases on startup (EXE builds only). When OFF, the panel still checks on startup and shows an update notice on the Notice page."
                    checked={config.auto_update_enabled === true}
                    onChange={(val) => updateConfig("auto_update_enabled", val)}
                />

                <ToggleSwitch
                    label="Auto Update Biome/Aura Data"
                    description="Automatically fetch latest biome/aura data from remote sources on startup"
                    checked={config.auto_update_biome_aura_data !== false}
                    onChange={(val) => updateConfig("auto_update_biome_aura_data", val)}
                />

                <ToggleSwitch
                    label="Auto-Start Macro After Inactivity"
                    description={`Automatically start only the safe Idle Mode cycle after ${config.auto_start_idle_minutes || 15} min of user inactivity. Requires the EndSol app and Roblox to already be running; it does not rejoin or start Roblox.`}
                    checked={config.auto_start_on_idle || false}
                    onChange={async (val) => {
                        await updateConfig("auto_start_on_idle", val);
                        try {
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
                    label="Enable Idle Mode"
                    description="Pause scheduled game actions. Biome and aura detection, Anti-AFK, Auto Reconnect and manual commands stay available."
                    checked={config.enable_idle_mode || false}
                    onChange={(val) => updateConfig("enable_idle_mode", val)}
                />

                <ToggleSwitch
                    label="Make Roblox instance on fullscreen"
                    description="With custom calibrations, use fullscreen when on or a maximized window when off. Presets use their own window mode."
                    checked={config.auto_roblox_fullscreen || false}
                    onChange={(val) => updateConfig("auto_roblox_fullscreen", val)}
                />

                <ToggleSwitch
                    label="AZERTY Keyboard Mode (experimental)"
                    description="Enable this if you currently using AZERTY keyboard layout :aga:"
                    checked={config.azerty_mode || false}
                    onChange={(val) => updateConfig("azerty_mode", val)}
                />
            </div>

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
        </>
    );
}
