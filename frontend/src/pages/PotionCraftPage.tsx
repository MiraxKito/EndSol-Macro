import { useState, useEffect } from "react";
import ToggleSwitch from "../components/ToggleSwitch";
import { useConfig } from "../contexts/ConfigContext";
import { useT } from "../i18n";

function useTextDraft(saved: string) {
    const [value, setValue] = useState(saved);
    useEffect(() => { setValue(saved); }, [saved]);
    return [value, setValue] as const;
}

export default function PotionCraftPage() {
    const { config, saveConfig: saveSharedConfig, profileAccount } = useConfig();
    const t = useT();
    const [potionFiles, setPotionFiles] = useState<string[]>([]);
    const [autoStateInfo, setAutoStateInfo] = useState("");
    const [potion1, setPotion1] = useTextDraft(config?.potion_file_1 ?? "");
    const [potion2, setPotion2] = useTextDraft(config?.potion_file_2 ?? "");
    const [potion3, setPotion3] = useTextDraft(config?.potion_file_3 ?? "");
    const [editingRecipe, setEditingRecipe] = useState(false);
    const [potionName, setPotionName] = useTextDraft(config?.potion_simple_name ?? "");
    const [addDelay, setAddDelay] = useTextDraft(String(config?.potion_add_wait ?? "0.9"));
    const [craftDelay, setCraftDelay] = useTextDraft(String(config?.potion_craft_wait ?? "3.5"));

    useEffect(() => { void refreshFiles(); }, []);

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

    if (!config) return null;
    const enableCrafting = config.enable_potion_crafting === true;
    const selectedPotion = config.selected_potion_file ?? "";
    const enableSwitching = !!config.enable_potion_switching;
    const switchInterval = Number(config.potion_switch_interval ?? 60);
    const craftMode = config.potion_craft_mode === "simple" ? "simple" : "recording";
    const occupancy = config.potion_occupancy === "partial" ? "partial" : "full";
    const partialInterval = Number(config.potion_partial_interval_min ?? 60);
    const partialDuration = Number(config.potion_partial_duration_min ?? 10);
    const target = config.potion_auto_target_state;
    const autoTarget = target === "on_craft" || target === "none" ? target : "on";

    const saveConfig = (key: string, value: unknown) => {
        void saveSharedConfig({ ...config, [key]: value });
    };

    const saveDelay = (key: string, value: string, minimum: number, fallback: string, setValue: (value: string) => void) => {
        const delay = Number(value);
        const saved = value.trim() && Number.isFinite(delay) ? String(Math.max(minimum, delay)) : fallback;
        setValue(saved);
        saveConfig(key, saved);
    };

    const handleNumberChange = (val: string) => {
        const num = parseInt(val) || 0;
        saveConfig("potion_switch_interval", num);
    };

    const openRecorder = async () => {
        if (profileAccount) return;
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
        if (profileAccount) return;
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
                            const ready = craftMode === "simple" ? potionName.trim() : selectedPotion;
                            if (v && !ready) {
                                setEditingRecipe(true);
                                return;
                            }
                            setEditingRecipe(false);
                            saveConfig("enable_potion_crafting", v);
                        }}
                    />
                </div>

                {!enableCrafting && <button type="button" className="btn btn-secondary" aria-expanded={editingRecipe}
                    onClick={() => setEditingRecipe(!editingRecipe)}>{t("Set up crafting")}</button>}
                {(enableCrafting || editingRecipe) && <div style={{ borderLeft: "2px solid var(--border)", paddingLeft: 16, margin: "12px 0" }}>
                    {!enableCrafting && <p role="status" className="form-hint">{t("Choose a recipe or enter a potion name, then enable Auto Craft.")}</p>}
                    <label className="form-label" style={{ display: "block" }} htmlFor="potion-method">{t("Crafting method")}</label>
                    <select className="form-input" id="potion-method" style={{ maxWidth: "100%" }} value={craftMode}
                        onChange={event => {
                            const mode = event.target.value;
                            const ready = mode === "simple" ? potionName.trim() : selectedPotion;
                            if (enableCrafting && !ready) setEditingRecipe(true);
                            void saveSharedConfig({ ...config, potion_craft_mode: mode, enable_potion_crafting: enableCrafting && !!ready });
                        }}>
                        <option value="recording">{t("Recorded recipe")}</option>
                        <option value="simple">{t("Simple crafting by name")}</option>
                    </select>
                    {craftMode === "simple" ? (
                        <div className="form-group" style={{ marginTop: "12px" }}>
                            <label className="form-label">Potion name (searched in the crafting list)</label>
                            <input
                                className="form-input"
                                value={potionName}
                                placeholder="e.g. Lucky Potion"
                                onChange={(e) => setPotionName(e.target.value)}
                                onBlur={() => {
                                    if (enableCrafting && !potionName.trim() && !enableSwitching) {
                                        setEditingRecipe(true);
                                        void saveSharedConfig({ ...config, potion_simple_name: "", enable_potion_crafting: false });
                                    } else saveConfig("potion_simple_name", potionName);
                                }}
                            />
                        </div>
                    ) : (
                        <div className="form-group" style={{ marginTop: "12px" }}>
                            <label className="form-label">Selected Recipe</label>
                            <PotionDropdown
                                value={selectedPotion}
                                onChange={(v: string) => { saveConfig("selected_potion_file", v); }}
                                placeholder="— Select a recipe file —"
                            />
                        </div>
                    )}

                    {craftMode === "recording" && (
                    <div style={{ display: "flex", gap: "8px", alignItems: "center", marginBottom: "12px" }}>
                        {!profileAccount && <button className="btn btn-accent" onClick={openRecorder} style={{ fontSize: "12px", padding: "6px 12px" }}>
                            ⏺ Open Potion Recorder
                        </button>}
                        <button className="btn" onClick={refreshFiles} style={{ fontSize: "12px", padding: "6px 12px", backgroundColor: "#374151", color: "white", border: "1px solid var(--border-color)" }}>
                            🔄 Refresh Files
                        </button>
                    </div>
                    )}

                </div>}

                {enableCrafting && <>
                    <div className="form-group">
                        <label className="form-label">Crafting occupancy</label>
                        <select
                            className="form-input"
                            value={occupancy}
                            onChange={(e) => { saveConfig("potion_occupancy", e.target.value); }}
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
                                    onChange={(e) => { const n = parseInt(e.target.value) || 60; saveConfig("potion_partial_interval_min", n); }}
                                />
                            </div>
                            <div className="form-group" style={{ flex: 1 }}>
                                <label className="form-label">Crafting time per session (minutes)</label>
                                <input
                                    type="number"
                                    className="form-input"
                                    value={partialDuration}
                                    onChange={(e) => { const n = parseInt(e.target.value) || 10; saveConfig("potion_partial_duration_min", n); }}
                                />
                            </div>
                        </div>
                    )}
                </>}

                {enableCrafting && craftMode === "simple" && (
                    <div style={{ border: "1px solid var(--border-color)", borderRadius: 6, padding: "12px", marginBottom: "12px" }}>
                        <label className="form-label">{t("Auto button target")}</label>
                        <select
                            className="form-input"
                            style={{ marginTop: 8 }}
                            value={autoTarget}
                            onChange={(e) => { saveConfig("potion_auto_target_state", e.target.value); }}
                        >
                            <option value="on">Target: auto-add only (ON, green)</option>
                            <option value="on_craft">Target: auto-add + AUTO CRAFT (dark turquoise)</option>
                            <option value="none">{t("No auto use")}</option>
                        </select>
                        {!profileAccount && <div style={{ display: "flex", gap: "8px", marginTop: 10, flexWrap: "wrap" }}>
                            <button className="btn" onClick={checkAutoState} style={{ fontSize: "12px", padding: "6px 10px", backgroundColor: "#374151", color: "white", border: "1px solid var(--border-color)" }}>
                                🔍 Check current state
                            </button>
                        </div>}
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

            {enableCrafting && <div className="card">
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
                    onChange={(v) => { saveConfig("enable_potion_switching", v); }}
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

            </div>}
        </div>
    );
}
