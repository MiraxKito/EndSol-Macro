import { useConfig } from "../contexts/ConfigContext";
import ToggleSwitch from "../components/ToggleSwitch";
import { useT } from "../i18n";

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
    const { config, saveConfig, error } = useConfig();
    const t = useT();

    if (error) return <div style={{ padding: "20px", color: "red" }}>Error: {error}</div>;
    if (!config) return <div style={{ padding: "20px" }}>Loading...</div>;

    const updateConfig = (key: string, value: any) => {
        saveConfig({ ...config, [key]: value });
    };

    const handleFishingFailsafeToggle = (enabled: boolean) => {
        if (!enabled) {
            updateConfig("fishing_failsafe_rejoin", false);
            return;
        }

        const reconnectEnabled = Boolean(config.auto_reconnect);
        if (!reconnectEnabled) {
            updateConfig("fishing_failsafe_rejoin", false);
            alert("you need to enable reconnect feature for fishing failsafe to work");
            if (typeof (window as any).onNavigateTab === "function") {
                (window as any).onNavigateTab("misc");
            }
            return;
        }

        updateConfig("fishing_failsafe_rejoin", true);
    };

    const handleFishingMerchantMTPToggle = (enabled: boolean) => {
        if (enabled && config.fishing_use_merchant_ocr_every_x_fish) {
            alert("Please disable 'Check merchant on roblox chat (OCR) every x fishes' before enabling the Auto Merchant using Merchant Teleporter every x fishes.");
            return;
        }
        updateConfig("fishing_use_merchant_every_x_fish", enabled);
    };

    const handleFishingMerchantOCRToggle = (enabled: boolean) => {
        if (enabled && config.fishing_use_merchant_every_x_fish) {
            alert("Please disable 'Use merchant teleporter every x fishes' before enabling merchant OCR detection.");
            return;
        }
        updateConfig("fishing_use_merchant_ocr_every_x_fish", enabled);
    };

    const fishingMode = config.fishing_mode || false;
    const fishingFailsafe = config.fishing_failsafe_rejoin || false;
    const fishSellingEnabled = config.fishing_enable_selling || false;
    const equipAuraBeforeMovement = config.fishing_equip_aura_before_movement || false;
    const fishingMerchantEnabled = config.fishing_use_merchant_every_x_fish || false;
    const fishingBrScEnabled = config.fishing_use_br_sc_every_x_fish || false;

    const displayAllCalibrationsOnScreen = async () => {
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
                <p>Run fishing logic while suppressing other automatic feature loops</p>
            </div>

            <div className="card">
                <div className="card-header">
                    <div className="card-icon">🎣</div>
                    <div>
                        <h3>Fishing Mode</h3>
                        <p>When enabled, the macro runs fishing logic and pauses most other automations</p>
                    </div>
                </div>

                <ToggleSwitch
                    label="Enable Fishing Mode"
                    description="Auto Pop Buff still has priority and will interrupt fishing. Remote Control stays enabled."
                    checked={fishingMode}
                    onChange={(val) => updateConfig("fishing_mode", val)}
                />

                {fishingMode && <>
                <div className="form-row" style={{ marginTop: "8px" }}>
                    <div className="form-group">
                        <label className="form-label">Fishing actions delay (in miliseconds)</label>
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
                            If you get stuck or fall short while walking during fishing or fish selling (due to low FPS), increase this (e.g. 1.1 or 1.25). Higher multiplier = character walks for longer (otherwise keep it at 1.0 if you got consistent fps around 60+)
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
                                let val = parseFloat(e.target.value);
                                if (isNaN(val) || val < 1.0) updateConfig("fishing_playback_multiplier", "1.0");
                            }}
                            style={{ width: "90px" }}
                        />
                    </div>
                </div>
                {Number(config.fishing_playback_multiplier) < 1 && (
                    <div className="info-banner" style={{ marginTop: "5px", color: "var(--warning-color, #ffaa00)" }}>
                        ⚠️ If you set fish path multiplier below 1.0, the macro will automatically default it back to 1.0 :aga:
                    </div>
                )}

                <ToggleSwitch
                    label="Fishing failsafe (two missed routes)"
                    description="Request a rejoin after two confirmed route failures in a row. A missing bite alone does not count if the fishing button is hidden."
                    checked={fishingFailsafe}
                    onChange={handleFishingFailsafeToggle}
                />

                <ToggleSwitch
                    label="Enable fish selling"
                    description="Automatically run fish selling flow after enough catches."
                    checked={fishSellingEnabled}
                    onChange={(val) => updateConfig("fishing_enable_selling", val)}
                />
                <ToggleSwitch
                    id="reverse-fishing"
                    label={t("Reverse Fishing")}
                    description={t("Visit the fish shop when Fishing Mode starts, then sell at the usual catch count.")}
                    checked={Boolean(config.fishing_reverse)}
                    disabled={!fishSellingEnabled}
                    onChange={(val) => updateConfig("fishing_reverse", val)}
                />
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
                            <input
                                className="form-input"
                                value={config.fishing_movement_aura_name || ""}
                                onChange={(e) => updateConfig("fishing_movement_aura_name", e.target.value)}
                                style={{ width: "220px" }}
                                placeholder="Enter aura name"
                            />
                        </div>
                    </div>
                )}

                <ToggleSwitch
                    label="Use merchant teleporter every x fishes"
                    description="Auto-buy. At a fishing break, use one Merchant Teleporter to visit the NPC, check the shop, and buy the items selected on the Merchant page. Then restart the fishing route."
                    checked={fishingMerchantEnabled}
                    onChange={handleFishingMerchantMTPToggle}
                />
                {fishingMerchantEnabled && (
                    <div className="form-row" style={{ marginTop: "8px" }}>
                        <div className="form-group">
                            <label className="form-label">Use merchant teleporter every x fish</label>
                            <input
                                className="form-input"
                                value={config.fishing_merchant_every_x_fish ?? "30"}
                                onChange={(e) => updateConfig("fishing_merchant_every_x_fish", e.target.value)}
                                style={{ width: "90px" }}
                            />
                        </div>
                    </div>
                )}

                <ToggleSwitch
                    label="Check merchant on roblox chat (OCR) every x fishes"
                    description="Webhook only. At a fishing break, scan Roblox chat for a new merchant announcement and send a Discord notification."
                    checked={config.fishing_use_merchant_ocr_every_x_fish || false}
                    onChange={handleFishingMerchantOCRToggle}
                />
                {config.fishing_use_merchant_ocr_every_x_fish && (
                    <div className="form-row" style={{ marginTop: "8px" }}>
                        <div className="form-group">
                            <label className="form-label">Check OCR every x fish</label>
                            <input
                                className="form-input"
                                value={config.fishing_merchant_ocr_every_x_fish_amt ?? "30"}
                                onChange={(e) => updateConfig("fishing_merchant_ocr_every_x_fish_amt", e.target.value)}
                                style={{ width: "90px" }}
                            />
                        </div>
                    </div>
                )}

                <ToggleSwitch
                    label="Use BR/SC every x fishes"
                    description="After x fish catches, run BR then SC with the usual OCR failsafe. If multiple flows trigger together, order is: sell -> merchant -> BR/SC."
                    checked={fishingBrScEnabled}
                    onChange={(val) => updateConfig("fishing_use_br_sc_every_x_fish", val)}
                />
                {fishingBrScEnabled && (
                    <div className="form-row" style={{ marginTop: "8px" }}>
                        <div className="form-group">
                            <label className="form-label">Use BR/SC every x fish</label>
                            <input
                                className="form-input"
                                value={config.fishing_br_sc_every_x_fish ?? "30"}
                                onChange={(e) => updateConfig("fishing_br_sc_every_x_fish", e.target.value)}
                                style={{ width: "90px" }}
                            />
                        </div>
                    </div>
                )}

                <div className="form-label" style={{ fontWeight: 600, marginTop: "12px" }}>Features that keep running while fishing:</div>

                <ToggleSwitch
                    label="Play Memory Match during fishing mode"
                    description="Allow the Memory Match loop to run while fishing mode is active."
                    checked={config.memory_match_play_on_fishing !== false}
                    onChange={(val) => updateConfig("memory_match_play_on_fishing", val)}
                />

                <ToggleSwitch
                    label="Play Quest Board during fishing mode"
                    description="Allow Quest Board checks at fishing breaks. Requires Enable Quest Board in Automated Actions."
                    checked={config.quest_board_play_with_fishing !== false}
                    onChange={(val) => updateConfig("quest_board_play_with_fishing", val)}
                />
                </>}

                {fishingMode && (
                    <div className="info-banner" style={{ marginTop: "10px" }}>
                        Fishing mode is active. If Auto claim daily quests is enabled, due quests are claimed after a catch or sale. Movements, potion crafting, periodic screenshots and aura screenshots are paused. Auto-merchant, BR/SC, Memory Match and Quest Board can still run if enabled above.
                    </div>
                )}
            </div>

            <div className="card">
                <div className="card-header">
                    <div className="card-icon">📍</div>
                    <div>
                        <h3>Fishing Calibration Values</h3>
                        <p>Edit these in Macro Calibrations &gt; Fishing Calibration</p>
                    </div>
                </div>

                <div style={{ marginBottom: "12px" }}>
                    <button
                        className="btn btn-sm"
                        style={{ whiteSpace: "nowrap", padding: "6px 12px" }}
                        onClick={displayAllCalibrationsOnScreen}
                    >
                        Display On Screen Calibration
                    </button>
                </div>

                <div className="settings-grid">
                    {FISHING_CALIBRATIONS.map((item) => (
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
