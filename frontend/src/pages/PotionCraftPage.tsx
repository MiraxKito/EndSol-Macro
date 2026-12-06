import { useState, useEffect, useRef } from "react";
import ToggleSwitch from "../components/ToggleSwitch";
import { useConfig } from "../contexts/ConfigContext";
import { useT } from "../i18n";

export default function PotionCraftPage() {
    const { config, saveConfig: saveSharedConfig } = useConfig();
    const t = useT();
    const configRef = useRef(config);
    useEffect(() => { configRef.current = config; }, [config]);
    const [enableCrafting, setEnableCrafting] = useState(false);
    const [selectedPotion, setSelectedPotion] = useState("");
    const [potionFiles, setPotionFiles] = useState<string[]>([]);

    const [enableSwitching, setEnableSwitching] = useState(false);
    const [switchInterval, setSwitchInterval] = useState(60);
    const [potion1, setPotion1] = useState("");
    const [potion2, setPotion2] = useState("");
    const [potion3, setPotion3] = useState("");

    const [craftMode, setCraftMode] = useState("recording");
    const [potionName, setPotionName] = useState("");
    const [occupancy, setOccupancy] = useState("full");
    const [partialInterval, setPartialInterval] = useState(60);
    const [partialDuration, setPartialDuration] = useState(10);
    const [autoTarget, setAutoTarget] = useState("on");
    const [addDelay, setAddDelay] = useState("0.9");
    const [craftDelay, setCraftDelay] = useState("3.5");
    const [autoStateInfo, setAutoStateInfo] = useState<string>("");
    const saveQueueRef = useRef<Promise<void>>(Promise.resolve());

    useEffect(() => {
        refreshFiles();
        loadConfig();
    }, []);

    useEffect(() => {
        const handler = () => { loadConfig(); };
        window.addEventListener("endsol:refresh", handler);
        const timer = window.setInterval(handler, 30000);
        return () => {
            window.removeEventListener("endsol:refresh", handler);
            window.clearInterval(timer);
        };
    }, []);

    const refreshFiles = async () => {
        try {
            if (window.pywebview?.api?.list_potion_files) {
                const files = await window.pywebview.api.list_potion_files() as string[];
                setPotionFiles(files);
            }
        } catch (e) {
            console.error("Failed to list files:", e);
        }
    };

    const loadConfig = async () => {
        try {
            if (window.pywebview && window.pywebview.api) {
                const cfg: any = await window.pywebview.api.get_config();
                if (cfg) {
                    if (typeof cfg.enable_potion_crafting === 'boolean') setEnableCrafting(cfg.enable_potion_crafting);
                    setSelectedPotion(cfg.selected_potion_file ?? "");
                    if (typeof cfg.enable_potion_switching === 'boolean') setEnableSwitching(cfg.enable_potion_switching);
                    setSwitchInterval(Number(cfg.potion_switch_interval ?? 60));
                    setPotion1(cfg.potion_file_1 ?? "");
                    setPotion2(cfg.potion_file_2 ?? "");
                    setPotion3(cfg.potion_file_3 ?? "");
                    setCraftMode(cfg.potion_craft_mode === "simple" ? "simple" : "recording");
                    setPotionName(cfg.potion_simple_name ?? "");
                    setOccupancy(cfg.potion_occupancy === "partial" ? "partial" : "full");
                    setPartialInterval(Number(cfg.potion_partial_interval_min ?? 60));
                    setPartialDuration(Number(cfg.potion_partial_duration_min ?? 10));
                    const target = cfg.potion_auto_target_state;
                    setAutoTarget(target === "on_craft" || target === "none" ? target : "on");
                    setAddDelay(String(cfg.potion_add_wait ?? "0.9"));
                    setCraftDelay(String(cfg.potion_craft_wait ?? "3.5"));
                }
            }
        } catch (e) {
            console.error("Failed to load config:", e);
        }
    };

    // The saves are chained so two quick changes cannot overwrite each other.
    const saveConfig = (key: string, value: any) => {
        saveQueueRef.current = saveQueueRef.current
            .then(async () => {
                const base = configRef.current ?? await window.pywebview?.api?.get_config?.();
                const updated = { ...(base || {}), [key]: value };
                configRef.current = updated;
                await saveSharedConfig(updated);
            })
            .catch((e) => {
                console.error("Failed to save config:", e);
            });
    };

    const saveDelay = (key: string, value: string, minimum: number, fallback: string, setValue: (value: string) => void) => {
        const delay = Number(value);
        const saved = value.trim() && Number.isFinite(delay) ? String(Math.max(minimum, delay)) : fallback;
        setValue(saved);
        saveConfig(key, saved);
    };

    const handleNumberChange = (val: string) => {
        const num = parseInt(val) || 0;
        setSwitchInterval(num);
        saveConfig("potion_switch_interval", num);
    };

    const openRecorder = async () => {
        try {
            if (window.pywebview?.api) {
                await window.pywebview.api.open_recorder_window_potion();
            }
        } catch (e) {
            console.error(e);
        }
    };

    // Helpers: Auto-state live check
    const checkAutoState = async () => {
        try {
            if (!window.pywebview?.api?.check_potion_auto_state) return;
            const res: any = await window.pywebview.api.check_potion_auto_state();
            if (res?.ok) {
                const st = res.state ?? "UNKNOWN";
                setAutoStateInfo(`Current Auto state: ${st}${res.color ? ` (RGB ${res.color.join(", ")})` : ""}`);
            } else {
                setAutoStateInfo(`Check failed: ${res?.error ?? "unknown error"}`);
            }
        } catch (e) {
            console.error(e);
        }
    };

    // UI Helpers
    const PotionDropdown = ({ value, onChange, placeholder }: any) => (
        <div style={{ position: "relative", width: "100%" }}>
            <select
                className="form-input"
                style={{ width: "100%" }}
                value={value}
                onChange={(e) => onChange(e.target.value)}
            >
                <option value="">{placeholder}</option>
                {potionFiles.map(f => (
                    <option key={f} value={f}>{f}</option>
                ))}
            </select>
        </div>
    );

    return (
        <div className="animate-fade-in">
            <div className="page-header">
                <h2>Potion Crafting</h2>
                <p>Record and replay Stella's potion crafting sequences</p>
            </div>

            {/* Corner Borders container style similar to Obby */}
            <div style={{ position: "relative", border: "1px solid var(--border-color)", padding: "20px", marginBottom: "20px", background: "var(--card-bg)" }}>
                <div className="corner-bracket tl"></div>
                <div className="corner-bracket tr"></div>
                <div className="corner-bracket bl"></div>
                <div className="corner-bracket br"></div>

                <div className="card-header">
                    <div className="card-icon">🧪</div>
                    <div>
                        <h3>Auto Craft</h3>
                        <p>{t("Craft by potion name or replay a recorded recipe.")}</p>
                    </div>
                </div>

                <div style={{ marginBottom: "15px" }}>
                    <ToggleSwitch
                        label="Enable Auto Craft"
                        description={t("Full mode reserves the game for crafting. Scheduled mode crafts in timed sessions.")}
                        checked={enableCrafting}
                        onChange={(v) => {
                            if (v && craftMode === "simple" && !potionName.trim()) {
                                alert("No potion name entered!\n\nEnter the potion name to craft before enabling Auto Craft in Simple mode.");
                                return;
                            }
                            if (v && craftMode === "recording" && !selectedPotion) {
                                alert("No potion recipe selected!\n\nPlease select a potion recipe file before enabling Auto Craft.");
                                return;
                            }
                            setEnableCrafting(v);
                            saveConfig("enable_potion_crafting", v);
                        }}
                    />
                </div>

                <ToggleSwitch
                    label="Simple crafting mode"
                    description={t("Select a potion by name and use the calibrated crafting buttons.")}
                    checked={craftMode === "simple"}
                    onChange={(v) => {
                        const mode = v ? "simple" : "recording";
                        setCraftMode(mode);
                        saveConfig("potion_craft_mode", mode);
                    }}
                />

                {craftMode === "simple" ? (
                    <div className="form-group" style={{ marginTop: "12px" }}>
                        <label className="form-label">Potion name (searched in the crafting list)</label>
                        <input
                            className="form-input"
                            value={potionName}
                            placeholder="e.g. Lucky Potion"
                            onChange={(e) => setPotionName(e.target.value)}
                            onBlur={() => saveConfig("potion_simple_name", potionName)}
                        />
                    </div>
                ) : (
                    <div className="form-group" style={{ marginTop: "12px" }}>
                        <label className="form-label">Selected Recipe</label>
                        <PotionDropdown
                            value={selectedPotion}
                            onChange={(v: string) => { setSelectedPotion(v); saveConfig("selected_potion_file", v); }}
                            placeholder="— Select a recipe file —"
                        />
                    </div>
                )}

                <div className="form-group">
                    <label className="form-label">Crafting occupancy</label>
                    <select
                        className="form-input"
                        value={occupancy}
                        onChange={(e) => { setOccupancy(e.target.value); saveConfig("potion_occupancy", e.target.value); }}
                    >
                        <option value="full">Full — craft non-stop while the macro runs</option>
                        <option value="partial">Scheduled — walk to the station and craft on a timer</option>
                    </select>
                </div>

                {occupancy === "partial" && (
                    <div style={{ display: "flex", gap: "12px" }}>
                        <div className="form-group" style={{ flex: 1 }}>
                            <label className="form-label">Session interval (minutes)</label>
                            <input
                                type="number"
                                className="form-input"
                                value={partialInterval}
                                onChange={(e) => { const n = parseInt(e.target.value) || 60; setPartialInterval(n); saveConfig("potion_partial_interval_min", n); }}
                            />
                        </div>
                        <div className="form-group" style={{ flex: 1 }}>
                            <label className="form-label">Crafting time per session (minutes)</label>
                            <input
                                type="number"
                                className="form-input"
                                value={partialDuration}
                                onChange={(e) => { const n = parseInt(e.target.value) || 10; setPartialDuration(n); saveConfig("potion_partial_duration_min", n); }}
                            />
                        </div>
                    </div>
                )}

                {craftMode === "recording" && (
                <div style={{ display: "flex", gap: "8px", alignItems: "center", marginBottom: "12px" }}>
                    <button className="btn btn-accent" onClick={openRecorder} style={{ fontSize: "12px", padding: "6px 12px" }}>
                        ⏺ Open Potion Recorder
                    </button>
                    <button className="btn" onClick={refreshFiles} style={{ fontSize: "12px", padding: "6px 12px", backgroundColor: "#374151", color: "white", border: "1px solid var(--border-color)" }}>
                        🔄 Refresh Files
                    </button>
                </div>
                )}

                {craftMode === "simple" && (
                    <div style={{ border: "1px solid var(--border-color)", borderRadius: 6, padding: "12px", marginBottom: "12px" }}>
                        <label className="form-label">{t("Auto button target")}</label>
                        <select
                            className="form-input"
                            style={{ marginTop: 8 }}
                            value={autoTarget}
                            onChange={(e) => { setAutoTarget(e.target.value); saveConfig("potion_auto_target_state", e.target.value); }}
                        >
                            <option value="on">Target: auto-add only (ON, green)</option>
                            <option value="on_craft">Target: auto-add + AUTO CRAFT (dark turquoise)</option>
                            <option value="none">{t("No auto use")}</option>
                        </select>
                        <div style={{ display: "flex", gap: "8px", marginTop: 10, flexWrap: "wrap" }}>
                            <button className="btn" onClick={checkAutoState} style={{ fontSize: "12px", padding: "6px 10px", backgroundColor: "#374151", color: "white", border: "1px solid var(--border-color)" }}>
                                🔍 Check current state
                            </button>
                        </div>
                        {autoStateInfo && (
                            <p style={{ fontSize: "0.8rem", color: "var(--text-bright)", marginTop: 8 }}>{autoStateInfo}</p>
                        )}
                        <details style={{ marginTop: 10 }}>
                            <summary>{t("Crafting delays")}</summary>
                            <div style={{ display: "flex", gap: 12, flexWrap: "wrap", marginTop: 8 }}>
                                <label>
                                    <span className="form-label">{t("Add / Cancel delay (s)")}</span>
                                    <input className="form-input" type="number" min="0.3" step="0.1" value={addDelay}
                                        onChange={(e) => setAddDelay(e.target.value)}
                                        onBlur={() => saveDelay("potion_add_wait", addDelay, 0.3, "0.9", setAddDelay)} />
                                </label>
                                <label>
                                    <span className="form-label">{t("Craft delay (s)")}</span>
                                    <input className="form-input" type="number" min="1" step="0.1" value={craftDelay}
                                        onChange={(e) => setCraftDelay(e.target.value)}
                                        onBlur={() => saveDelay("potion_craft_wait", craftDelay, 1, "3.5", setCraftDelay)} />
                                </label>
                            </div>
                        </details>
                    </div>
                )}

            </div>

            {/* Switching Section */}
            <div style={{ position: "relative", border: "1px solid var(--border-color)", padding: "20px", background: "var(--card-bg)" }}>
                <div className="corner-bracket tl"></div>
                <div className="corner-bracket tr"></div>
                <div className="corner-bracket bl"></div>
                <div className="corner-bracket br"></div>

                <div className="card-header">
                    <div className="card-icon">🔄</div>
                    <div>
                        <h3>Potion Switching</h3>
                        <p>Automatically switch between different potion recipes</p>
                    </div>
                </div>

                <ToggleSwitch
                    label="Enable potion switching"
                    description="Switch to next potion after interval"
                    checked={enableSwitching}
                    onChange={(v) => { setEnableSwitching(v); saveConfig("enable_potion_switching", v); }}
                />


                {enableSwitching && <>
                <div className="form-group" style={{ marginTop: "15px" }}>
                    <label className="form-label">Switch interval (seconds)</label>
                    <input
                        type="number"
                        className="form-input"
                        value={switchInterval}
                        onChange={(e) => handleNumberChange(e.target.value)}
                    />
                </div>

                <div className="form-group">
                    <label className="form-label">{craftMode === "simple" ? ("Potion name #1") : ("Select potion #1")}</label>
                    {craftMode === "simple" ? (
                        <input
                            className="form-input"
                            value={potion1}
                            placeholder="e.g. Lucky Potion"
                            onChange={(e) => setPotion1(e.target.value)}
                            onBlur={() => saveConfig("potion_file_1", potion1)}
                        />
                    ) : (
                        <PotionDropdown
                            value={potion1}
                            onChange={(v: string) => { setPotion1(v); saveConfig("potion_file_1", v); }}
                            placeholder="— None —"
                        />
                    )}
                </div>

                <div className="form-group">
                    <label className="form-label">{craftMode === "simple" ? ("Potion name #2") : ("Select potion #2")}</label>
                    {craftMode === "simple" ? (
                        <input
                            className="form-input"
                            value={potion2}
                            placeholder="e.g. Lucky Potion"
                            onChange={(e) => setPotion2(e.target.value)}
                            onBlur={() => saveConfig("potion_file_2", potion2)}
                        />
                    ) : (
                        <PotionDropdown
                            value={potion2}
                            onChange={(v: string) => { setPotion2(v); saveConfig("potion_file_2", v); }}
                            placeholder="— None —"
                        />
                    )}
                </div>

                <div className="form-group">
                    <label className="form-label">{craftMode === "simple" ? ("Potion name #3") : ("Select potion #3")}</label>
                    {craftMode === "simple" ? (
                        <input
                            className="form-input"
                            value={potion3}
                            placeholder="e.g. Lucky Potion"
                            onChange={(e) => setPotion3(e.target.value)}
                            onBlur={() => saveConfig("potion_file_3", potion3)}
                        />
                    ) : (
                        <PotionDropdown
                            value={potion3}
                            onChange={(v: string) => { setPotion3(v); saveConfig("potion_file_3", v); }}
                            placeholder="— None —"
                        />
                    )}
                </div>
                </>}

            </div>
        </div>
    );
}
