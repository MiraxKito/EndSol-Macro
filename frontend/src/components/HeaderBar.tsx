import { useState, useCallback, useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { useMusicPlayer } from "../contexts/MusicPlayerContext";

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

const SEARCH_INDEX = [
    { title: "Notice", tab: "notice", keywords: ["news", "updates", "announcements", "changelog"] },
    { title: "Webhook", tab: "webhook", keywords: ["discord", "webhook", "ping", "notification", "role", "server", "glitched", "dreamspace", "cyberspace", "url", "test", "high accuracy", "logs", "username"] },
    { title: "Stats", tab: "stats", keywords: ["statistics", "counters", "biome count", "merchant count", "session time", "reset stats", "reset statistics", "aura count"] },
    { title: "Status", tab: "status", keywords: ["modules", "active modules", "running", "diagnostics", "macro state", "enabled features", "session summary", "feature schedule", "logs"] },
    { title: "Automated Actions", tab: "misc", keywords: ["inventory", "delay", "screenshot", "quest board", "quest", "breakthrough", "daily quests", "claim daily", "biome record", "clip", "medal", "rare biome", "ocr failsafe", "biome randomizer", "br", "strange controller", "sc", "reconnect", "private server", "daily", "eden", "eden detection", "limbo", "item usage", "memory match", "memory", "minigame", "biome hunt", "meditation", "12h cooldown"] },
    { title: "Macro Calibrations", tab: "calibrations", keywords: ["calibrate", "positions", "window", "screen", "resolution", "align", "coordinates", "memory match grid", "grid region"] },
    { title: "Remote Control", tab: "remoteaccess", keywords: ["remote", "access", "control", "api", "discord bot", "token"] },
    { title: "Fishing", tab: "fishing", keywords: ["fish", "rod", "merchant teleporter", "fish failsafe", "sell all", "flarg", "minigame", "idle", "total fish caught"] },
    { title: "Merchant", tab: "merchant", keywords: ["merchant", "shop", "potions", "items", "buy", "teleport", "jester", "mari", "rin", "exchange"] },
    { title: "Auto Pop Buff", tab: "autopopbuff", keywords: ["auto pop", "buff", "potion", "fortune", "haste", "lucky", "speed", "universe", "heavenly", "oblivion", "custom items", "auto use"] },
    { title: "Auras", tab: "auras", keywords: ["aura", "record", "ping", "min rarity", "force", "clip", "user id", "keybind", "test", "global", "aura count", "total auras"] },
    { title: "Movements", tab: "movements", keywords: ["move", "walk", "jump", "obby", "macro", "path", "record", "replay"] },
    { title: "Custom Paths", tab: "custompaths", keywords: ["custom path", "record walk", "replay path", "memory match path", "quest board path", "waypoints"] },
    { title: "Potion Crafting", tab: "potioncraft", keywords: ["craft", "potion", "cauldron", "stella", "brew", "ingredients"] },
    { title: "Other Features", tab: "otherfeatures", keywords: ["anti", "afk", "idle", "reset character", "glitch effect", "system settings", "rare biome actions"] },
    { title: "Multiple-Instances", tab: "multiinstances", keywords: ["multiple instances", "multi instance", "multiaccount", "windows", "avaluate", "multiplerobloxinstances", "anti-afk", "accounts", "second roblox", "main window", "secondary windows", "instance alerts", "biome alerts", "aura alerts", "disconnect alerts", "main pid"] },
    { title: "Discord Webhook Customization", tab: "customization", keywords: ["custom", "background", "image", "theme", "webhook", "discord", "embed", "biome preview", "aura preview", "title", "description", "color"] },
    { title: "Panel Customization", tab: "panelcustomization", keywords: ["panel", "customization", "theme", "colors", "tabs", "font", "background", "gradient", "css", "title", "custom labels"] },
    { title: "Sol's Book", tab: "solbook", keywords: ["sol's book", "sols book", "wiki", "aura list", "items", "index", "gif", "rarities", "chances"] },
    { title: "Instructions", tab: "instructions", keywords: ["guide", "how to", "setup", "help", "start", "tutorial", "getting started"] },
    { title: "Credits", tab: "credits", keywords: ["credits", "contributors", "about"] },
    { title: "Donations <3", tab: "donations", keywords: ["donate", "donations", "boosty", "support the project"] },
    { title: "Music player", tab: "music", keywords: ["music", "player", "playlist", "track", "song", "audio", "favourite", "favorite", "repeat", "background music", "volume"] },
];

export default function HeaderBar({ isRunning, onToggle, theme, onThemeChange, isGlitching, setActiveTab, offlinePaused, eventTheme, onEventThemeChange }: HeaderBarProps) {
    const [alwaysOnTop, setAlwaysOnTop] = useState(false);
    // Custom dropdown: a native <select> cannot hold the event-theme toggle,
    // and the toggle belongs next to the presets it applies to.
    const [themeOpen, setThemeOpen] = useState(false);
    const themeMenuRef = useRef<HTMLDivElement>(null);
    const themeBtnRef = useRef<HTMLButtonElement>(null);
    const themePanelRef = useRef<HTMLDivElement>(null);
    // The header lives inside .main-content, which is overflow:hidden — an
    // absolutely positioned menu was clipped and the presets were unclickable.
    // Fixed coordinates keep the menu above the page.
    const [menuPos, setMenuPos] = useState<{ top: number; right: number } | null>(null);
    // The Panel Customization palette is a first-class theme ("My Palette").
    // Built-in presets must stay clickable: before this, the saved palette
    // variables were injected over EVERY preset and none of them did anything.
    // "My Palette" is always offered: it is the live Panel Customization
    // palette, and hiding it when the saved data was missing made the option
    // disappear from the picker entirely.
    const themeList = [...themes, { id: "custom", label: "My Palette" }];
    const [isImporting, setIsImporting] = useState(false);
    const [searchQuery, setSearchQuery] = useState("");
    const [searchResults, setSearchResults] = useState<any[]>([]);
    const [isSearchFocused, setIsSearchFocused] = useState(false);
    // The built-in music player is opened from the header.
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
                // Trigger config re-load without page reload (reload kills inline html windows)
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

    const handleSearchChange = (e: React.ChangeEvent<HTMLInputElement>) => {
        const q = e.target.value;
        setSearchQuery(q);
        if (!q.trim()) {
            setSearchResults([]);
            return;
        }

        const lowerQ = q.toLowerCase();
        const results = SEARCH_INDEX.map(item => {
            const indexStr = (item.title + " " + item.tab + " " + item.keywords.join(" ")).toLowerCase();
            return { item, match: indexStr.includes(lowerQ) };
        }).filter(x => x.match).map(x => x.item);

        setSearchResults(results);
    };

    const handleSearchSelect = (result: typeof SEARCH_INDEX[0]) => {
        if (result.tab === "music") {
            // The music player is a window of its own, not a page tab.
            setOpenMusic(true);
        } else if (setActiveTab) {
            setActiveTab(result.tab);
            setTimeout(() => {
                if ((window as any).find && searchQuery.trim().length >= 3) {
                    (window as any).find(searchQuery, false, false, true, false, false, false);
                }
            }, 300);
        }
        setSearchQuery("");
        setSearchResults([]);
        setIsSearchFocused(false);
    };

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

    const openThemeMenu = () => {
        const rect = themeBtnRef.current?.getBoundingClientRect();
        if (rect) {
            setMenuPos({
                top: rect.bottom + 8,
                right: Math.max(8, window.innerWidth - rect.right),
            });
        }
        setThemeOpen((open) => !open);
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
                <div style={{ position: "relative", marginRight: "10px" }}>
                    <div style={{ position: "absolute", left: "8px", top: "50%", transform: "translateY(-50%)", fontSize: "12px", color: "var(--text-muted)", pointerEvents: "none" }}>
                        🔍
                    </div>
                    <input
                        type="text"
                        className="form-input"
                        placeholder="Filter index"
                        value={searchQuery}
                        onChange={handleSearchChange}
                        onFocus={() => setIsSearchFocused(true)}
                        onBlur={() => setTimeout(() => setIsSearchFocused(false), 200)}
                        style={{
                            width: "110px",
                            fontSize: "12px",
                            padding: "4px 8px 4px 26px"
                        }}
                    />
                    {isSearchFocused && searchResults.length > 0 && (
                        <div style={{
                            position: "absolute",
                            top: "100%",
                            right: 0,
                            marginTop: "8px",
                            background: "var(--bg-card)",
                            border: "1px solid var(--border)",
                            borderRadius: "var(--radius-md)",
                            boxShadow: "0 4px 12px rgba(0,0,0,0.5)",
                            zIndex: 1000,
                            minWidth: "200px",
                            maxHeight: "300px",
                            overflowY: "auto"
                        }}>
                            {searchResults.map((res, i) => (
                                <div
                                    key={i}
                                    onClick={() => handleSearchSelect(res)}
                                    style={{
                                        padding: "8px 12px",
                                        cursor: "pointer",
                                        borderBottom: i < searchResults.length - 1 ? "1px solid rgba(255,255,255,0.1)" : "none",
                                        fontSize: "12px",
                                        transition: "background 0.2s ease"
                                    }}
                                    onMouseEnter={(e) => (e.currentTarget.style.background = "rgba(255,255,255,0.05)")}
                                    onMouseLeave={(e) => (e.currentTarget.style.background = "transparent")}
                                >
                                    <div style={{ color: "var(--text-primary)", fontWeight: 500, marginBottom: "2px" }}>{res.title}</div>
                                    <div style={{ color: "var(--text-muted)", fontSize: "11px" }}>Switch to {res.tab} tab ➜</div>
                                </div>
                            ))}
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
                        marginRight: "10px",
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
                        marginRight: "10px",
                        whiteSpace: "nowrap",
                        flexShrink: 0
                    }}
                >
                    🎵
                </button>

                <span style={{ fontSize: "12px", color: "var(--text-secondary)", marginRight: "6px" }}>
                    Macro Theme:
                </span>
                <div ref={themeMenuRef} style={{ position: "relative" }}>
                    <button
                        ref={themeBtnRef}
                        type="button"
                        className="form-input theme-picker-btn"
                        onClick={openThemeMenu}
                        onWheel={handleThemeWheel}
                        aria-haspopup="listbox"
                        aria-expanded={themeOpen}
                        title="Macro theme and event overlays"
                        style={{
                            width: "150px",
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
                            {eventTheme ? "🎃 " : ""}{activeTheme.label}
                        </span>
                        <span style={{ fontSize: "10px", opacity: 0.7 }}>▾</span>
                    </button>
                    {themeOpen && menuPos && createPortal(
                        <div
                            ref={themePanelRef}
                            role="listbox"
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
                                        // Apply the preset directly as well: the
                                        // panel must change even if the config
                                        // round-trip is slow or rejected.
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
                                    Event themes
                                </span>
                                <span style={{ fontSize: "10px", color: "var(--text-muted)" }}>{eventTheme ? "ON" : "OFF"}</span>
                            </label>
                            <div style={{ padding: "2px 8px 6px", fontSize: "10px", lineHeight: 1.45, color: "var(--text-muted)" }}>
                                Seasonal overlay for the current event (Halloween now). Presets are unaffected.
                            </div>
                        </div>,
                        document.body
                    )}
                </div>
            </div>
        </div>
    );
}
