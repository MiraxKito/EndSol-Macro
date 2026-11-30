import { useState, useCallback, useEffect, useMemo, useRef } from "react";
import { createPortal } from "react-dom";
import { useMusicPlayer } from "../contexts/MusicPlayerContext";
import { searchSettings, type SettingsResult } from "../data/settingsSearch";
import { useT } from "../i18n";

interface HeaderBarProps {
    isRunning: boolean;
    onToggle: () => void;
    theme: string;
    onThemeChange: (theme: string) => void;
    isGlitching: boolean;
    setActiveTab?: (tab: string) => void;
    hasCustomPalette?: boolean;
    offlinePaused: boolean;
    eventTheme: boolean;
    adoThemeAvailable: boolean;
    onEventThemeChange: (enabled: boolean) => void;
}

const themes = [
    { id: "midnight", label: "Midnight" },
    { id: "solar", label: "Solar" },
    { id: "arctic", label: "Arctic" },
    { id: "neon", label: "Neon" },
    { id: "sunset", label: "Sunset" },
    { id: "ocean", label: "Ocean" },
    { id: "forest", label: "Forest" },
    { id: "cyberpunk", label: "Cyberpunk" },
    { id: "lavender", label: "Lavender" },
];

export default function HeaderBar({ isRunning, onToggle, theme, onThemeChange, isGlitching, setActiveTab, offlinePaused, eventTheme, adoThemeAvailable, onEventThemeChange }: HeaderBarProps) {
    const [alwaysOnTop, setAlwaysOnTop] = useState(false);
    const [themeOpen, setThemeOpen] = useState(false);
    const themeMenuRef = useRef<HTMLDivElement>(null);
    const themeBtnRef = useRef<HTMLButtonElement>(null);
    const themePanelRef = useRef<HTMLDivElement>(null);
    // Keep the menu outside the clipped header.
    const [menuPos, setMenuPos] = useState<{ top: number; right: number } | null>(null);
    const themeList = [...themes, { id: "custom", label: "My Palette" }];
    const [isImporting, setIsImporting] = useState(false);
    const t = useT();
    const [searchQuery, setSearchQuery] = useState("");
    const searchResults = useMemo(() => searchSettings(searchQuery, t), [searchQuery, t]);
    const [searchIndex, setSearchIndex] = useState(0);
    const [isSearchFocused, setIsSearchFocused] = useState(false);
    const searchOpen = isSearchFocused && !!searchQuery.trim();
    const music = useMusicPlayer();
    const setOpenMusic = music.setOpen;

    const toggleAlwaysOnTop = async () => {
        const next = !alwaysOnTop;
        try {
            if (window.pywebview && window.pywebview.api) {
                await window.pywebview.api.set_always_on_top(next);
            }
            setAlwaysOnTop(next);
        } catch { /* browser fallback */ }
    };

    const handleImportConfig = async () => {
        if (isImporting) return;
        setIsImporting(true);
        try {
            if (!window.pywebview || !window.pywebview.api) return;
            const result = await window.pywebview.api.import_config() as { success: boolean; error?: string };
            if (result && result.success) {
                // Reloading the page can blank inline WebView windows.
                if (typeof (window as any).onConfigUpdated === "function") {
                    (window as any).onConfigUpdated();
                }
            } else if (result && result.error && result.error !== "No file selected") {
                alert("Import failed: " + result.error);
            }
        } catch (e) {
            alert("Import failed: " + e);
        } finally {
            setIsImporting(false);
        }
    };

    const handleSearchSelect = (result: SettingsResult) => {
        if (result.tab === "music") {
            setOpenMusic(true);
        } else if (result.tab === "theme") {
            requestAnimationFrame(() => openThemeMenu(true));
        } else {
            setActiveTab?.(result.tab);
            if (result.target) requestAnimationFrame(() => {
                const field = document.getElementById(result.target!);
                field?.scrollIntoView({ block: "center" });
                field?.focus({ preventScroll: true });
            });
        }
        setSearchQuery("");
        setSearchIndex(0);
        setIsSearchFocused(false);
    };

    const handleSearchKey = (e: React.KeyboardEvent<HTMLInputElement>) => {
        if (e.key === "Escape") {
            setIsSearchFocused(false);
            return;
        }
        if (!searchResults.length) return;
        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            e.preventDefault();
            setIsSearchFocused(true);
            setSearchIndex(index => (index + (e.key === "ArrowDown" ? 1 : searchResults.length - 1)) % searchResults.length);
        } else if (e.key === "Enter" && searchOpen) {
            e.preventDefault();
            handleSearchSelect(searchResults[searchIndex] || searchResults[0]);
        }
    };

    useEffect(() => {
        if (searchOpen) document.getElementById(`settings-result-${searchIndex}`)?.scrollIntoView({ block: "nearest" });
    }, [searchIndex, searchOpen]);

    const handleThemeWheel = useCallback((e: React.WheelEvent) => {
        e.preventDefault();
        const idx = themeList.findIndex((t) => t.id === theme);
        if (idx === -1) return;
        const next = e.deltaY > 0
            ? (idx + 1) % themeList.length
            : (idx - 1 + themeList.length) % themeList.length;
        onThemeChange(themeList[next].id);
    }, [theme, onThemeChange, themeList]);

    const activeTheme = themeList.find((t) => t.id === theme) || themeList[0];

    const openThemeMenu = (force?: boolean) => {
        const rect = themeBtnRef.current?.getBoundingClientRect();
        if (rect) {
            setMenuPos({
                top: rect.bottom + 8,
                right: Math.max(8, window.innerWidth - rect.right),
            });
        }
        setThemeOpen((open) => force ?? !open);
    };

    useEffect(() => {
        if (!themeOpen) return;
        const onDocClick = (event: MouseEvent) => {
            const target = event.target as Node;
            const inButton = themeMenuRef.current?.contains(target);
            const inPanel = themePanelRef.current?.contains(target);
            if (!inButton && !inPanel) {
                setThemeOpen(false);
            }
        };
        const onKey = (event: KeyboardEvent) => {
            if (event.key === "Escape") setThemeOpen(false);
        };
        const onViewport = () => setThemeOpen(false);
        document.addEventListener("click", onDocClick);
        document.addEventListener("keydown", onKey);
        window.addEventListener("resize", onViewport);
        window.addEventListener("scroll", onViewport, true);
        return () => {
            document.removeEventListener("click", onDocClick);
            document.removeEventListener("keydown", onKey);
            window.removeEventListener("resize", onViewport);
            window.removeEventListener("scroll", onViewport, true);
        };
    }, [themeOpen]);

    return (
        <div className={`header-bar ${isGlitching ? "glitch-no-drag" : ""}`}>
            <div className="header-left">
                <button
                    className={`btn ${isRunning ? "btn-stop" : "btn-start"}`}
                    onClick={onToggle}
                    tabIndex={-1}
                    onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                            e.preventDefault();
                            e.stopPropagation();
                        }
                    }}
                    style={{
                        padding: "4px 12px",
                        fontSize: "12px",
                        whiteSpace: "nowrap",
                        flexShrink: 0
                    }}
                >
                    {isRunning ? "■ Stop (F2)" : "▶ Start (F1)"}
                </button>

                <div className={`status-badge ${isRunning ? (offlinePaused ? "offline" : "running") : "idle"}`}>
                    <span className="status-dot" />
                    {isRunning ? (offlinePaused ? "Offline" : "Running") : "Idle"}
                </div>

                <button
                    className={`pin-btn ${alwaysOnTop ? "active" : ""}`}
                    onClick={toggleAlwaysOnTop}
                    title={alwaysOnTop ? "Unpin from top" : "Always on top"}
                >
                    📌
                </button>
            </div>

            <div className="header-right">
                <div className="header-search" onBlur={e => {
                    if (!e.currentTarget.contains(e.relatedTarget)) setIsSearchFocused(false);
                }}>
                    <span className="header-search-icon" aria-hidden="true">🔍</span>
                    <input
                        type="search"
                        role="combobox"
                        className="form-input"
                        aria-label={t("Search settings")}
                        placeholder={t("Search settings")}
                        aria-expanded={searchOpen}
                        aria-controls={searchOpen ? "settings-results" : undefined}
                        aria-activedescendant={searchOpen && searchResults.length ? `settings-result-${searchIndex}` : undefined}
                        value={searchQuery}
                        onChange={e => { setSearchQuery(e.target.value); setSearchIndex(0); setIsSearchFocused(true); }}
                        onFocus={() => setIsSearchFocused(true)}
                        onKeyDown={handleSearchKey}
                    />
                    {searchOpen && (
                        <div id="settings-results" role="listbox" aria-label={t("Search settings")} className="header-search-results">
                            {searchResults.length ? searchResults.map((res, i) => (
                                <button type="button" id={`settings-result-${i}`} key={res.title}
                                    role="option" aria-selected={i === searchIndex}
                                    onMouseEnter={() => setSearchIndex(i)}
                                    onMouseDown={e => e.preventDefault()}
                                    onClick={() => handleSearchSelect(res)}>
                                    {t(res.title)}
                                </button>
                            )) : <div className="header-search-empty">{t("No matching settings")}</div>}
                        </div>
                    )}
                </div>

                {(window as any).isSafeMode && (
                    <button
                        className="btn btn-stop"
                        onClick={async () => {
                            if (window.confirm("Are you sure you want to completely exit the macro?")) {
                                try {
                                    await window.pywebview?.api?.close_window();
                                    window.close();
                                    setTimeout(() => {
                                        document.body.innerHTML = '<div style="background:#111;color:#fff;height:100vh;display:flex;align-items:center;justify-content:center;font-family:sans-serif;"><h1>Macro Terminated. You can close this tab.</h1></div>';
                                    }, 500);
                                } catch (e) {
                                    console.error("Exit failed", e);
                                    window.close();
                                }
                            }
                        }}
                        style={{
                            fontSize: "11px",
                            padding: "4px 8px",
                            marginRight: "10px",
                            backgroundColor: "#e74c3c",
                            border: "1px solid rgba(255,255,255,0.1)",
                            color: "white"
                        }}
                    >
                        Exit Macro
                    </button>
                )}

                <button
                    className="btn btn-import"
                    onClick={handleImportConfig}
                    disabled={isImporting}
                    title="Import a config.json file"
                    style={{
                        fontSize: "11px",
                        padding: "4px 8px",
                        cursor: isImporting ? "wait" : "pointer",
                        whiteSpace: "nowrap",
                        flexShrink: 0
                    }}
                >
                    {isImporting ? "Importing..." : "Import Config"}
                </button>

                <button
                    className="btn"
                    onClick={() => setOpenMusic(true)}
                    title="Music player"
                    style={{
                        fontSize: "13px",
                        padding: "3px 9px",
                        whiteSpace: "nowrap",
                        flexShrink: 0
                    }}
                >
                    🎵
                </button>

                <span className="header-theme-label">{t("Macro Theme:")}</span>
                <div ref={themeMenuRef} style={{ position: "relative" }}>
                    <button
                        ref={themeBtnRef}
                        type="button"
                        className="form-input theme-picker-btn"
                        onClick={() => openThemeMenu()}
                        onWheel={handleThemeWheel}
                        aria-haspopup="dialog"
                        aria-expanded={themeOpen}
                        title="Macro theme and event overlays"
                        style={{
                            fontSize: "12px",
                            padding: "4px 8px",
                            cursor: "pointer",
                            textAlign: "left",
                            display: "flex",
                            alignItems: "center",
                            justifyContent: "space-between",
                            gap: "6px",
                        }}
                    >
                        <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                            {activeTheme.label}
                        </span>
                        <span style={{ fontSize: "10px", opacity: 0.7 }}>▾</span>
                    </button>
                    {themeOpen && menuPos && createPortal(
                        <div
                            ref={themePanelRef}
                            role="dialog"
                            aria-label={t("Macro Theme")}
                            style={{
                                position: "fixed",
                                top: menuPos?.top ?? 0,
                                right: menuPos?.right ?? 0,
                                width: "210px",
                                background: "var(--bg-card)",
                                border: "1px solid var(--border)",
                                borderRadius: "var(--radius-md)",
                                boxShadow: "0 8px 24px rgba(0,0,0,0.55)",
                                zIndex: 1200,
                                padding: "6px",
                            }}
                        >
                            <div style={{ padding: "2px 8px 6px", fontSize: "10px", letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--text-muted)" }}>
                                Presets
                            </div>
                            {themeList.map((t) => (
                                <button
                                    key={t.id}
                                    type="button"
                                    role="option"
                                    aria-selected={t.id === theme}
                                    onClick={() => {
                                        // Preview the preset before the settings save.
                                        document.body.setAttribute("data-theme", t.id);
                                        onThemeChange(t.id);
                                        setThemeOpen(false);
                                    }}
                                    style={{
                                        display: "flex",
                                        width: "100%",
                                        alignItems: "center",
                                        justifyContent: "space-between",
                                        gap: "8px",
                                        padding: "6px 8px",
                                        background: t.id === theme ? "rgba(124,108,255,0.18)" : "transparent",
                                        border: "none",
                                        borderRadius: "6px",
                                        color: "var(--text-primary)",
                                        fontSize: "12px",
                                        textAlign: "left",
                                        cursor: "pointer",
                                    }}
                                >
                                    <span>{t.label}</span>
                                    {t.id === theme && <span style={{ color: "var(--accent)" }}>✓</span>}
                                </button>
                            ))}
                            <div style={{ height: 1, background: "var(--border)", margin: "6px 4px" }} />
                            <label
                                style={{
                                    display: "flex",
                                    alignItems: "center",
                                    justifyContent: "space-between",
                                    gap: "8px",
                                    padding: "6px 8px",
                                    borderRadius: "6px",
                                    cursor: "pointer",
                                    fontSize: "12px",
                                    color: "var(--text-primary)",
                                }}
                            >
                                <span style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                                    <input
                                        type="checkbox"
                                        checked={eventTheme}
                                        onChange={(e) => onEventThemeChange(e.target.checked)}
                                        style={{ accentColor: "var(--accent)" }}
                                    />
                                    {t("Event themes")}
                                </span>
                                <span style={{ fontSize: "10px", color: "var(--text-muted)" }}>{eventTheme ? "ON" : "OFF"}</span>
                            </label>
                            <div style={{ padding: "2px 8px 6px", fontSize: "10px", lineHeight: 1.45, color: "var(--text-muted)" }}>
                                {adoThemeAvailable ? "Ado’s Takeover" : t("No seasonal theme is active.")}
                            </div>
                        </div>,
                        document.body
                    )}
                </div>
            </div>
        </div>
    );
}
