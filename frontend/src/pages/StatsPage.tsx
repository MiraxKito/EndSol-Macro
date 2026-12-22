import { useState, useEffect, useRef, useCallback, useContext } from "react";
import { useConfig } from "../contexts/ConfigContext";
import { useToast } from "../contexts/ToastContext";
import { useT } from "../i18n";
import { isTrackedBiome } from "../data/biomes";
import { PanelEffectsContext } from "../contexts/PanelEffectsContext";
import { isLinuxDesktop } from "../utils/desktop";

const GLITCH_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789!@#$%^&*()[]{}<>?/\\|~`";

// ── Biome categories (matches backend base_support.py) ──
type BiomeCategoryKey = "weather" | "biome" | "rare" | "event" | "concert" | "admin" | "other";

const BIOME_CATEGORIES: Record<string, BiomeCategoryKey> = {
    NORMAL: "weather", WINDY: "weather", RAINY: "weather", SNOWY: "weather",
    "SAND STORM": "biome", HELL: "biome", STARFALL: "biome",
    HEAVEN: "biome", CORRUPTION: "biome", NULL: "biome",
    "LOST FOREST": "biome",
    GLITCHED: "rare", DREAMSPACE: "rare", CYBERSPACE: "rare", SINGULARITY: "rare",
    "THE RADIANT FOREST": "rare",
    "PUMPKIN MOON": "event", GRAVEYARD: "event", "BLOOD RAIN": "event",
    AURORA: "event", EGGLAND: "event", "BLAZING SUN": "event", INCINERATOR: "event",
    "THE HYPERSPACE REALM": "admin", "\u8d64\u3044\u6e80\u6708": "admin",
    "THE NULL'S EXISTENCE": "admin", "THE CITADEL OF ORDERS": "admin",
};

const CATEGORY_LABELS: Record<BiomeCategoryKey, string> = {
    weather: "Weather",
    biome: "Biomes",
    rare: "Rare",
    event: "Event (Limited)",
    concert: "Concerts",
    admin: "Admin (Dev Event)",
    other: "Other / Unlisted",
};

const CATEGORY_ORDER: BiomeCategoryKey[] = ["weather", "biome", "rare", "event", "concert", "admin", "other"];

const activityMetrics = {
    biomes: "Biomes", auras: "Auras", merchants: "Merchants", fish: "Fish caught", mm_pairs: "Memory Match pairs",
};
type ActivityDay = { date: string } & Partial<Record<keyof typeof activityMetrics, number>>;

function ActivityHistory() {
    const t = useT();
    const [days, setDays] = useState<ActivityDay[]>([]);
    const [range, setRange] = useState(7);
    const [busy, setBusy] = useState(false);
    const [failed, setFailed] = useState(false);
    const refresh = async () => {
        if (busy) return;
        setBusy(true);
        setFailed(false);
        try {
            const result = await window.pywebview?.api?.get_daily_activity_history?.();
            if (!Array.isArray(result?.days)) throw new Error("History unavailable");
            setDays(result.days);
        } catch {
            setFailed(true);
        } finally {
            setBusy(false);
        }
    };
    const first = new Date(Date.now() - (range - 1) * 86400000).toISOString().slice(0, 10);
    const selected = days.filter(day => day.date >= first);

    return <details className="card" onToggle={event => { if (event.currentTarget.open) void refresh(); }}>
        <summary>{t("Activity by day")}</summary>
        <div className="setting-row" style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
            <select className="form-input" value={range} aria-label={t("Activity period")}
                onChange={event => setRange(Number(event.target.value))}>
                <option value={1}>{t("Today (UTC)")}</option>
                <option value={7}>{t("Last 7 days")}</option>
                <option value={14}>{t("Last 14 days")}</option>
            </select>
            <button type="button" className="btn btn-secondary" disabled={busy}
                onClick={() => void refresh()}>{t(busy ? "Loading…" : "Refresh")}</button>
        </div>
        {failed && <p role="status">{t("Could not load activity history.")}</p>}
        {!selected.length && !busy && !failed && <p>{t("No activity recorded for this period.")}</p>}
        {!!selected.length && <div style={{ overflowX: "auto" }}>
            <table style={{ width: "100%", textAlign: "center", borderSpacing: "10px 6px" }}>
                <thead><tr><th scope="col">{t("Date (UTC)")}</th>
                    {Object.values(activityMetrics).map(label => <th scope="col" key={label}>{t(label)}</th>)}
                </tr></thead>
                <tbody>{selected.map(day => <tr key={day.date}>
                    <th scope="row">{day.date}</th>
                    {(Object.keys(activityMetrics) as Array<keyof typeof activityMetrics>).map(key =>
                        <td key={key}>{(day[key] ?? 0).toLocaleString()}</td>)}
                </tr>)}</tbody>
                {selected.length > 1 && <tfoot><tr><th scope="row">{t("Total")}</th>
                    {(Object.keys(activityMetrics) as Array<keyof typeof activityMetrics>).map(key => <td key={key}>
                        {selected.reduce((sum, day) => sum + (day[key] ?? 0), 0).toLocaleString()}
                    </td>)}
                </tr></tfoot>}
            </table>
        </div>}
    </details>;
}

const FALLBACK_BIOME_COLORS: Record<string, string> = {
    "WINDY": "#9ae5ff",
    "RAINY": "#027cbd",
    "SNOWY": "#Dceff9",
    "SAND STORM": "#8F7057",
    "HELL": "#ff4719",
    "STARFALL": "#011ab7",
    "CORRUPTION": "#6d32a8",
    "NULL": "#838383",
    "GLITCHED": "#bfff00",
    "DREAMSPACE": "#ea9dda",
    "CYBERSPACE": "#0A1A3D",
    "AURORA": "#56d6a0",
    "HEAVEN": "#dfaf63",
    "EGGLAND": "#d4fc8d",
    "SINGULARITY": "#cf4023",
    "LOST FOREST": "#27F55E",
    "THE RADIANT FOREST": "#8A48A8",
    "PUMPKIN MOON": "#FF6600",
    "GRAVEYARD": "#4A4A4A",
    "BLOOD RAIN": "#CC0000",
    "BLAZING SUN": "#FF6B00",
    "INCINERATOR": "#3b1f1f",
    "THE HYPERSPACE REALM": "#9b59b6",
    "\u8d64\u3044\u6e80\u6708": "#cc0000",
    "THE NULL'S EXISTENCE": "#1a1a2e",
    "THE CITADEL OF ORDERS": "#c0a030",
};

function GlitchText() {
    const [text, setText] = useState("GLITCHED");
    const frameRef = useRef(0);
    const lastUpdateRef = useRef(0);

    const generateGlitchString = useCallback(() => {
        const len = 6 + Math.floor(Math.random() * 12);
        const chars: string[] = [];
        for (let i = 0; i < len; i++) {
            if (i > 0 && i % 4 === 0 && Math.random() > 0.5) {
                chars.push("-");
            } else {
                chars.push(GLITCH_CHARS[Math.floor(Math.random() * GLITCH_CHARS.length)]);
            }
        }
        return `[${chars.join("")}]`;
    }, []);

    useEffect(() => {
        const animate = (timestamp: number) => {
            if (timestamp - lastUpdateRef.current > 35) {
                setText(generateGlitchString());
                lastUpdateRef.current = timestamp;
            }
            frameRef.current = requestAnimationFrame(animate);
        };
        frameRef.current = requestAnimationFrame(animate);
        return () => cancelAnimationFrame(frameRef.current);
    }, [generateGlitchString]);

    return (
        <span className="glitch-text">{text}</span>
    );
}

export default function StatsPage({ active = true }: { active?: boolean }) {
    const { config, error, sessionDuration, lastStartTime, isMacroRunning, biomeColors, biomeCatalog } = useConfig();
    const effectQuality = useContext(PanelEffectsContext);
    const { showToast } = useToast();
    const t = useT();
    const [elapsedDisplay, setElapsedDisplay] = useState("00:00:00");
    const [showResetModal, setShowResetModal] = useState(false);
    const [resetCooldown, setResetCooldown] = useState(5);

    // Confirmation button unlocks after a 5s cooldown so it can't be
    // clicked reflexively the moment the dialog appears.
    useEffect(() => {
        if (!showResetModal) return;
        setResetCooldown(5);
        const timer = window.setInterval(() => {
            setResetCooldown(prev => (prev > 0 ? prev - 1 : 0));
        }, 1000);
        return () => window.clearInterval(timer);
    }, [showResetModal]);

    const closeResetModal = () => setShowResetModal(false);

    const doResetStats = async () => {
        if (resetCooldown > 0) return;
        closeResetModal();
        try {
            const api = window.pywebview?.api;
            if (!api?.reset_stats) {
                showToast("Reset is not available in this build.", "error");
                return;
            }
            const result = await api.reset_stats() as { success: boolean; error?: string };
            if (result?.success) showToast("Statistics reset.", "success");
            else showToast(result?.error || "Failed to reset statistics.", "error");
        } catch {
            showToast("Failed to reset statistics.", "error");
        }
    };

    useEffect(() => {
        const updateTimer = () => {
            let totalMs = sessionDuration;
            if (isMacroRunning && lastStartTime) {
                totalMs += (Date.now() - lastStartTime);
            }

            const hours = Math.floor(totalMs / (1000 * 60 * 60));
            const minutes = Math.floor((totalMs % (1000 * 60 * 60)) / (1000 * 60));
            const seconds = Math.floor((totalMs % (1000 * 60)) / 1000);

            const pad = (n: number) => n.toString().padStart(2, "0");
            setElapsedDisplay(`${pad(hours)}:${pad(minutes)}:${pad(seconds)}`);
        };

        updateTimer();
        const interval = setInterval(updateTimer, 1000);
        return () => clearInterval(interval);
    }, [sessionDuration, lastStartTime, isMacroRunning]);

    function getBiomeColor(biome: string): string {
        return biomeColors[biome] || FALLBACK_BIOME_COLORS[biome] || "#9ca3af";
    }

    if (error) return (
        <div style={{ padding: "20px", color: "#ef4444" }}>
            <h3>Error Loading Stats</h3>
            <p>{error}</p>
        </div>
    );

    if (!config) return <div style={{ padding: "20px" }}>Loading stats...</div>;

    const biomeCounts = config.biome_counts || {};
    const merchantCounts = config.merchant_counts || {};
    const totalMerchants = Object.values(merchantCounts).reduce((a, b) => a + Number(b), 0);

    const allKnownBiomes = new Set([...Object.keys(BIOME_CATEGORIES), ...Object.keys(biomeCatalog)].filter(isTrackedBiome));
    const grouped: Record<BiomeCategoryKey, string[]> = { weather: [], biome: [], rare: [], event: [], concert: [], admin: [], other: [] };
    for (const biome of allKnownBiomes) {
        const category = biomeCatalog[biome]?.category || BIOME_CATEGORIES[biome];
        const group = CATEGORY_ORDER.find(key => key === category) ?? "other";
        grouped[group].push(biome);
    }
    const displayName = (name: string) => biomeCatalog[name]?.display_name || name;
    for (const group of Object.values(grouped)) group.sort((a, b) => displayName(a).localeCompare(displayName(b)));
    const totalConcerts = grouped.concert.reduce((sum, name) => sum + Number(biomeCounts[name] || 0), 0);
    const totalBiomes = [...allKnownBiomes].reduce((sum, name) => sum + Number(biomeCounts[name] || 0), 0) - totalConcerts;

    return (
        <>
            <div className="page-header">
                <h2>{t("Stats")}</h2>
                <p>{t("Session statistics and biome encounter history")}</p>
            </div>

            {active && !isLinuxDesktop && !!window.pywebview?.api?.get_daily_activity_history && <ActivityHistory />}

            <div className="card">
                <div className="card-header">
                    <div className="card-icon">⏱️</div>
                    <div>
                        <h3>{t("Session Overview")}</h3>
                        <p>{t("Current macro session statistics")}</p>
                    </div>
                    <button
                        className="btn btn-secondary"
                        style={{ marginLeft: "auto" }}
                        title={t("Reset biomes, merchants, auras and session time")}
                        onClick={() => setShowResetModal(true)}
                    >
                        {t("Reset stats")}
                    </button>
                </div>

                <div className="stats-grid">
                    <div className="stat-card accent">
                        <div className="stat-value">{elapsedDisplay}</div>
                        <div className="stat-label">{t("Session Time")}</div>
                    </div>
                    <div className="stat-card">
                        <div className="stat-value">{totalBiomes.toLocaleString()}</div>
                        <div className="stat-label">{t("Total Biomes Founds")}</div>
                    </div>
                    <div className="stat-card">
                        <div className="stat-value">{totalMerchants.toLocaleString()}</div>
                        <div className="stat-label">{t("Merchants Found")}</div>
                    </div>
                    {grouped.concert.length > 0 && (
                        <div className="stat-card">
                            <div className="stat-value">{totalConcerts.toLocaleString()}</div>
                            <div className="stat-label">{t("Concerts Found")}</div>
                        </div>
                    )}
                </div>
            </div>

            {/* ── Biome Counts by Category ── */}
            {CATEGORY_ORDER.map((cat) => {
                const biomes = grouped[cat];
                if (biomes.length === 0) return null;
                return (
                    <div className="card" key={cat} id={cat === "concert" ? "concert-stats" : undefined}>
                        <div className="card-header">
                            <div className="card-icon">
                                {cat === "weather" ? "🌤️" : cat === "biome" ? "🗺️" : cat === "rare" ? "💎" : cat === "event" ? "🎪" : cat === "concert" ? "♫" : cat === "admin" ? "🔧" : "❓"}
                            </div>
                            <div>
                                <h3>{t(CATEGORY_LABELS[cat])}</h3>
                                {cat !== "concert" && <p>{biomes.length} biome{biomes.length !== 1 ? "s" : ""} discovered</p>}
                            </div>
                        </div>

                        <div className="stats-grid">
                            {biomes.map((name) => (
                                <div key={name} className="stat-card">
                                    <div className="stat-value">{biomeCounts[name] || 0}</div>
                                    <div className="stat-label" style={{ color: getBiomeColor(name) }}>
                                        {name === "GLITCHED" && active && effectQuality === "full" ? <GlitchText /> : displayName(name)}
                                    </div>
                                </div>
                            ))}
                        </div>
                    </div>
                );
            })}

            {showResetModal && (
                <div className="biome-confirm-overlay" onClick={closeResetModal}>
                    <div
                        className="biome-confirm-modal"
                        style={{ borderRadius: 0 }}
                        onClick={(e) => e.stopPropagation()}
                    >
                        <div className="biome-confirm-icon">⚠️</div>
                        <h3 className="biome-confirm-title">{t("Reset statistics?")}</h3>
                        <p style={{ color: "var(--text-muted, #999)", margin: "0 0 18px" }}>
                            {t("Biome, merchant and aura counters plus session time will be wiped. This cannot be undone.")}
                        </p>
                        <div style={{ display: "flex", gap: 10, justifyContent: "center" }}>
                            <button className="btn btn-secondary" onClick={closeResetModal}>{t("Cancel")}</button>
                            <button className="btn btn-stop" disabled={resetCooldown > 0} onClick={doResetStats}>
                                {resetCooldown > 0 ? `Wait ${resetCooldown}s…` : t("Yes, reset everything")}
                            </button>
                        </div>
                    </div>
                </div>
            )}
        </>
    );
}
