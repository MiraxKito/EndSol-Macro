import { useConfig } from "../contexts/ConfigContext";
import ToggleSwitch from "../components/ToggleSwitch";
import { useT } from "../i18n";
import AuraNameInput from "../components/AuraNameInput";
import { BIOME_SELECTOR_VISIBLE } from "../data/biomeSelector";

type FishingCalibrationItem = {
    key: string;
    label: string;
    isRegion?: boolean;
    fallback: number[];
};

const FISHING_CALIBRATIONS: FishingCalibrationItem[] = [
    { key: "fishing_detect_pixel", label: "Fishing Detect Pixel", fallback: [1176, 836] },
    { key: "fishing_click_position", label: "Start Fishing Button", fallback: [862, 843] },
    { key: "fishing_midbar_sample_pos", label: "Mid Bar Sample Position", fallback: [955, 767] },
    { key: "fishing_close_button_pos", label: "Close Catch Result (X)", fallback: [1113, 342] },
    { key: "fishing_bar_region", label: "Fishing Bar Region", isRegion: true, fallback: [757, 762, 405, 21] },
    { key: "fishing_flarg_dialogue_box", label: "Captain Flarg Dialogue Box", fallback: [1046, 782] },
    { key: "fishing_shop_open_button", label: "Open Fishing Shop", fallback: [616, 938] },
    { key: "fishing_shop_sell_tab", label: "Fishing Shop Sell Tab", fallback: [1285, 312] },
    { key: "fishing_shop_close_button", label: "Close Fishing Shop", fallback: [1458, 269] },
    { key: "fishing_shop_first_fish", label: "First Fish In Shop", fallback: [827, 404] },
    { key: "fishing_shop_sell_all_button", label: "Sell All Button", fallback: [662, 799] },
    { key: "fishing_confirm_sell_all_button", label: "Confirm Sell All Button", fallback: [800, 619] },
];

function formatPoint(value: any, fallback: number[]) {
    const arr = Array.isArray(value) ? value : fallback;
    return `[${Number(arr[0]) || 0}, ${Number(arr[1]) || 0}]`;
}

function formatRegion(value: any, fallback: number[]) {
    const arr = Array.isArray(value) ? value : fallback;
    return `[${Number(arr[0]) || 0}, ${Number(arr[1]) || 0}, ${Number(arr[2]) || 0}, ${Number(arr[3]) || 0}]`;
}

export default function FishingPage() {
    const { config, saveConfig, error, isMacroRunning, profileAccount } = useConfig();
    const t = useT();

    if (error) return <div style={{ padding: "20px", color: "red" }}>Error: {error}</div>;
    if (!config) return <div style={{ padding: "20px" }}>Loading...</div>;

    const updateConfig = (key: string, value: any) => {
        void saveConfig({ ...config, [key]: value }).catch(() => {});
    };

    const changeMerchant = (mode: string) => {
        void saveConfig({
            ...config,
            fishing_use_merchant_every_x_fish: mode === "teleport",
            fishing_use_merchant_ocr_every_x_fish: mode === "chat",
        }).catch(() => {});
    };

    const spotOnly = config.fishing_on_spot === true;
    const fishingMode = config.fishing_mode || false;
    const calibrations = spotOnly ? FISHING_CALIBRATIONS.slice(0, 5) : FISHING_CALIBRATIONS;
    const fishingFailsafe = config.fishing_failsafe_rejoin || false;
    const fishSellingEnabled = config.fishing_enable_selling || false;
    const equipAuraBeforeMovement = config.fishing_equip_aura_before_movement || false;
    const merchantMode = config.fishing_use_merchant_every_x_fish ? "teleport" :
        config.fishing_use_merchant_ocr_every_x_fish ? "chat" : "off";
    const merchantInterval = merchantMode === "chat" ? "fishing_merchant_ocr_every_x_fish_amt" :
        "fishing_merchant_every_x_fish";
    const fishingBrScEnabled = config.fishing_use_br_sc_every_x_fish || false;
    const fishingBsEnabled = BIOME_SELECTOR_VISIBLE && !!config.fishing_use_bs_every_x_fish;

    const displayAllCalibrationsOnScreen = async () => {
        if (profileAccount) return;
        try {
            if ((window as any).pywebview?.api?.display_all_fishing_calibrations_on_screen) {
                await (window as any).pywebview.api.display_all_fishing_calibrations_on_screen(3500);
            }
        } catch (e) {
            console.error("Failed to display fishing calibrations on screen:", e);
            alert("Failed to display fishing calibrations on screen: " + e);
        }
    };

    return (
        <>
            <div className="page-header">
                <h2>Fishing</h2>
                <p>{t("Choose how to fish before you start the macro.")}</p>
            </div>

            <div className="card">
                <ToggleSwitch
                    id="fish-in-place"
                    label={t("Fish in place")}
                    description={t("Only cast, reel in and close the result. Routes, selling, Remote Control, webhooks and all other automation stay off.")}
                    checked={spotOnly}
                    disabled={isMacroRunning}
                    onChange={value => updateConfig("fishing_on_spot", value)}
                />
                {spotOnly && <div className="info-banner" style={{ display: "block", marginTop: 10 }}>
                    <strong>{t("Stand by the water until Fish appears. Press F1 to start and F2 to stop.")}</strong>
                    <p style={{ margin: "6px 0" }}>{t("You can watch a video on another screen. Keep Roblox in focus and the cursor over the game. If you switch windows, bring Fish back into view to resume.")}</p>
                    <span>{t("Your usual settings are saved. Turn this off to use them again.")}</span>
                </div>}
                {isMacroRunning && <p className="form-label" style={{ marginTop: 8 }}>{t("Stop the macro before changing fishing modes.")}</p>}
            </div>

            {!spotOnly && <div className="card">
                <div className="card-header">
                    <div className="card-icon">🎣</div>
                    <div>
                        <h3>Fishing Mode</h3>
                        <p>When enabled, the macro runs fishing logic and pauses most other automations</p>
                    </div>
                </div>

                <ToggleSwitch
                    label="Enable Fishing Mode"
                    description={profileAccount ? t("Use the full fishing cycle and this account's selected activities.") : "Auto Pop Buff still has priority and will interrupt fishing. Remote Control stays enabled."}
                    checked={fishingMode}
                    onChange={(val) => updateConfig("fishing_mode", val)}
                />

                {fishingMode && <>
                <div className="form-row" style={{ marginTop: "8px" }}>
                    <div className="form-group">
                        <label className="form-label">{t("Fishing action delay (ms)")}</label>
                        <input
                            className="form-input"
                            value={config.fishing_actions_delay_ms ?? "200"}
                            onChange={(e) => updateConfig("fishing_actions_delay_ms", e.target.value)}
                            style={{ width: "90px" }}
                        />
                    </div>
                </div>

                <div className="form-row" style={{ marginTop: "15px", marginLeft: "10px", paddingBottom: "10px" }}>
                    <div className="form-group">
                        <label className="form-label" style={{ fontWeight: "bold" }}>Fishing Path Playback Multiplier (FPS Compensation)</label>
                        <p style={{ margin: "2px 0 8px 0", fontSize: "0.85em", color: "var(--text-color)", opacity: 0.8 }}>
                            {t("If you fall short on the way to the water or shop, try 1.1 or 1.25. Leave it at 1.0 if the route works.")}
                        </p>
                        <input
                            className="form-input"
                            type="number"
                            step="0.01"
                            min="1.0"
                            max="2.0"
                            value={config.fishing_playback_multiplier ?? "1.0"}
                            onChange={(e) => updateConfig("fishing_playback_multiplier", e.target.value)}
                            onBlur={(e) => {
                                const val = Number(e.target.value);
                                if (!Number.isFinite(val) || val < 1) updateConfig("fishing_playback_multiplier", "1.0");
                                else if (val > 2) updateConfig("fishing_playback_multiplier", "2.0");
                            }}
                            style={{ width: "90px" }}
                        />
                    </div>
                </div>
                {config.auto_reconnect && <ToggleSwitch
                    label="Fishing failsafe (two missed routes)"
                    description="Request a rejoin after two confirmed route failures in a row. A missing bite alone does not count if the fishing button is hidden."
                    checked={fishingFailsafe}
                    onChange={value => updateConfig("fishing_failsafe_rejoin", value)}
                />}

                <ToggleSwitch
                    label="Enable fish selling"
                    description="Automatically run fish selling flow after enough catches."
                    checked={fishSellingEnabled}
                    onChange={(val) => updateConfig("fishing_enable_selling", val)}
                />
                {fishSellingEnabled && <ToggleSwitch
                    id="reverse-fishing"
                    label={t("Reverse Fishing")}
                    description={t("Visit the fish shop when Fishing Mode starts, then sell at the usual catch count.")}
                    checked={Boolean(config.fishing_reverse)}
                    onChange={(val) => updateConfig("fishing_reverse", val)}
                />}
                {fishSellingEnabled && (
                    <div className="form-row" style={{ marginTop: "8px" }}>
                        <div className="form-group">
                            <label className="form-label">Sell after x fish</label>
                            <input
                                className="form-input"
                                value={config.fishing_sell_after_x_fish ?? "30"}
                                onChange={(e) => updateConfig("fishing_sell_after_x_fish", e.target.value)}
                                style={{ width: "90px" }}
                            />
                        </div>
                        <div className="form-group">
                            <label className="form-label">Sell how many fish</label>
                            <input
                                className="form-input"
                                value={config.fishing_sell_how_many_fish ?? "1"}
                                onChange={(e) => updateConfig("fishing_sell_how_many_fish", e.target.value)}
                                style={{ width: "90px" }}
                            />
                        </div>
                    </div>
                )}

                <ToggleSwitch
                    label="Equip an aura before movement"
                    description="Before walking to fish or sell fish, equip the aura name below using Aura calibration points."
                    checked={equipAuraBeforeMovement}
                    onChange={(val) => updateConfig("fishing_equip_aura_before_movement", val)}
                />
                {equipAuraBeforeMovement && (
                    <div className="form-row" style={{ marginTop: "8px" }}>
                        <div className="form-group">
                            <label className="form-label">Aura name to equip</label>
                            <AuraNameInput
                                className="form-input"
                                value={config.fishing_movement_aura_name || ""}
                                onValueChange={value => updateConfig("fishing_movement_aura_name", value)}
                                style={{ width: "220px" }}
                                placeholder="Enter aura name"
                            />
                        </div>
                    </div>
                )}

                <div className="form-row" style={{ marginTop: 14, gap: 12, flexWrap: "wrap" }}>
                    <div className="form-group">
                        <label className="form-label" htmlFor="fishing-merchant">{t("Merchant check")}</label>
                        <select id="fishing-merchant" className="form-input" value={merchantMode}
                            onChange={event => changeMerchant(event.target.value)}>
                            <option value="off">{t("Off")}</option>
                            <option value="teleport">{t("Merchant Teleporter · buy selected items")}</option>
                            <option value="chat">{t("Roblox chat · notify only")}</option>
                        </select>
                    </div>
                    {merchantMode !== "off" && <div className="form-group">
                        <label className="form-label" htmlFor="fishing-merchant-count">{t("Every N catches")}</label>
                        <input id="fishing-merchant-count" className="form-input" type="number" min="1" max="100000"
                            value={config[merchantInterval] ?? "30"}
                            onChange={event => updateConfig(merchantInterval, event.target.value)}
                            style={{ width: 90 }} />
                    </div>}
                </div>
                {merchantMode !== "off" && <small style={{ color: "var(--text-secondary)" }}>{t(merchantMode === "chat"
                    ? "Webhook only. At a fishing break, scan Roblox chat for a new merchant announcement and send a Discord notification."
                    : "Auto-buy. At a fishing break, use one Merchant Teleporter to visit the NPC, check the shop, and buy the items selected on the Merchant page. Then restart the fishing route.")}</small>}

                <ToggleSwitch
                    label={t("Use BR/SC between catches")}
                    description={t("After the configured number of catches, use SC then BR if due. Fish sales and merchant visits take priority.")}
                    checked={fishingBrScEnabled}
                    onChange={(val) => updateConfig("fishing_use_br_sc_every_x_fish", val)}
                />
                {BIOME_SELECTOR_VISIBLE && <ToggleSwitch
                    label={t("Use BS between catches")}
                    description={t("Use the Drive chosen in Automated Actions after the configured number of catches. SC and BR take priority.")}
                    checked={fishingBsEnabled}
                    onChange={value => updateConfig("fishing_use_bs_every_x_fish", value)}
                />}
                {fishingBsEnabled && !config.bs_drive && <p className="form-hint">{t("Choose a Drive before using Biome Selector.")}</p>}
                {(fishingBrScEnabled || fishingBsEnabled) && (
                    <div className="form-row" style={{ marginTop: "8px" }}>
                        <div className="form-group">
                            <label className="form-label">{BIOME_SELECTOR_VISIBLE ? "Use BR/SC/BS every x fish" : "Use BR/SC every x fish"}</label>
                            <input
                                className="form-input"
                                value={config.fishing_br_sc_every_x_fish ?? "30"}
                                onChange={(e) => updateConfig("fishing_br_sc_every_x_fish", e.target.value)}
                                style={{ width: "90px" }}
                            />
                        </div>
                    </div>
                )}

                {(config.memory_match_enabled || config.quest_board_enabled) && (
                    <div className="form-label" style={{ fontWeight: 600, marginTop: 12 }}>{t("Run other activities between catches")}</div>
                )}
                {config.memory_match_enabled && <ToggleSwitch
                    label="Play Memory Match during fishing mode"
                    description="Allow the Memory Match loop to run while fishing mode is active."
                    checked={config.memory_match_play_on_fishing !== false}
                    onChange={(val) => updateConfig("memory_match_play_on_fishing", val)}
                />}
                {config.quest_board_enabled && <ToggleSwitch
                    label="Play Quest Board during fishing mode"
                    description="Allow Quest Board checks at fishing breaks. Requires Enable Quest Board in Automated Actions."
                    checked={config.quest_board_play_with_fishing !== false}
                    onChange={(val) => updateConfig("quest_board_play_with_fishing", val)}
                />}
                </>}

                {fishingMode && (
                    <div className="info-banner" style={{ marginTop: "10px" }}>
                        {t(BIOME_SELECTOR_VISIBLE ? "After a catch, the macro sells first, checks the merchant, then uses SC, BR and BS if due. Movements, crafting and automatic screenshots stay paused while fishing." : "After a catch, the macro sells first, checks the merchant, then uses SC and BR if due. Movements, crafting and automatic screenshots stay paused while fishing.")}
                    </div>
                )}
            </div>}

            <div className="card">
                <div className="card-header">
                    <div className="card-icon">📍</div>
                    <div>
                        <h3>Fishing Calibration Values</h3>
                        <p>Edit these in Macro Calibrations &gt; Fishing Calibration</p>
                    </div>
                </div>

                {!profileAccount && <div style={{ marginBottom: "12px" }}>
                    <button
                        className="btn btn-sm"
                        style={{ whiteSpace: "nowrap", padding: "6px 12px" }}
                        disabled={spotOnly && isMacroRunning}
                        onClick={displayAllCalibrationsOnScreen}
                    >
                        Display On Screen Calibration
                    </button>
                </div>}

                <div className="settings-grid">
                    {calibrations.map((item) => (
                        <div
                            key={item.key}
                            className="setting-row"
                            style={{ display: "grid", gridTemplateColumns: "1fr auto", alignItems: "center", gap: "8px" }}
                        >
                            <span className="setting-label">{t(item.label)}</span>
                            <code>
                                {item.isRegion
                                    ? formatRegion((config as any)[item.key], item.fallback)
                                    : formatPoint((config as any)[item.key], item.fallback)}
                            </code>
                        </div>
                    ))}
                </div>
            </div>
        </>
    );
}
