import { useConfig } from "../contexts/ConfigContext";
import { useState, useEffect } from "react";
import { BUILTIN_CALIBRATION_PRESETS } from "../data/calibrationPresets";
import { BIOME_SELECTOR_VISIBLE } from "../data/biomeSelector";
import { useT } from "../i18n";

type CalibrationField = {
    key: string;
    label: string;
    isRegion?: boolean;
};

type CalibrationGroup = {
    id: string;
    label: string;
    color: string;
    fields: CalibrationField[];
};

type ReviewKind = "preset" | "import" | "saved" | "undo";
type Workbench = {
    rect: number[] | null; reference: number[] | null; monitor?: number; scale?: string; mode?: string;
    match: string; editable: boolean; states: Record<string, string>; sources: Record<string, string>;
    preset?: { resolution?: string; scale?: string; mode?: string; source?: string };
};
type Review = {
    token: string; kind: ReviewKind; provided: number; changed: string[]; outside: string[];
    untouched: number; match: string; client_rect: number[] | null; scale?: string; mode?: string;
};
type Result = { success: boolean; reason?: string; error?: string; validation_errors?: string[] };
type Saved = { name: string; valid: boolean };
type WorkbenchApi = {
    get_calibration_workbench(): Promise<Workbench>;
    list_calibrations(): Promise<{ profiles: Saved[] }>;
    save_named_calibration(name: string, keys?: string[]): Promise<Result & { name?: string }>;
    review_calibration_change(kind: ReviewKind, value?: unknown): Promise<Result & Review>;
    confirm_calibration_change(token: string): Promise<Result & { count?: number }>;
    check_calibrated_button(key: string): Promise<{ status: string }>;
    export_calibration_file(name: string): Promise<Result>;
    display_calibration_overview(fields: { key: string; label: string; color: string }[], hint: string, filtered?: boolean): Promise<Result>;
};

type MouseActionRequirement = {
    feature: string;
    page: string;
    calibrations: string[];
};

export const CALIBRATION_GROUPS: CalibrationGroup[] = [
    {
        id: "movements",
        label: "Movements Calibration",
        color: "#d4a843",
        fields: [
            { key: "collections_button", label: "Collection Menu" },
            { key: "exit_collections_button", label: "Exit Collection" },
            { key: "chat_hover_pos", label: "Roblox Chat Box" },
            { key: "chat_tab_ocr_pos", label: "Chat Tab OCR Region (Here or Server Message)", isRegion: true },
            { key: "chat_here_tab_pos", label: "Here Tab (near its left edge)" },
            { key: "chat_close_button", label: "Roblox Chat Icon (to close chat box)" },
            { key: "roblox_graphics_ocr_region", label: "Roblox Settings Panel OCR Region (entire menu, tabs and controls)", isRegion: true },
            { key: "chat_box_ocr_pos", label: "Chat Box OCR Region (to reads text inside Roblox chat)", isRegion: true },

        ]
    },
    {
        id: "quest",
        label: "Quest Claim Calibration",
        color: "#d4a843",
        fields: [
            { key: "quest_menu", label: "Quest Menu Button" },
            { key: "quest1_button", label: "Quest 1 Position" },
            { key: "quest2_button", label: "Quest 2 Position" },
            { key: "quest3_button", label: "Quest 3 Position" },
            { key: "claim_quest_button", label: "Claim Button" },
            { key: "quest_reroll_button", label: "Reroll Button" },
        ]
    },
    {
        id: "merchant",
        label: "Merchant Calibrations",
        color: "#7c5bf5",
        fields: [
            { key: "merchant_open_button", label: "Open Button" },
            { key: "merchant_leave_button", label: "Merchant Leave Button" },
            { key: "jester_exchange_button", label: "Jester Exchange Button" },
            { key: "merchant_dialogue_box", label: "Dialogue Box" },
            { key: "purchase_amount_button", label: "Amount Input" },
            { key: "purchase_button", label: "Purchase Button" },
            { key: "autobuy_set_to_max_button", label: "Autobuy - Set to Max" },
            { key: "jester_exchange_set_to_max_button", label: "Jester Exchange - Set to Max" },
            { key: "first_item_merchant_slot_pos", label: "First Item Slot" },
            { key: "second_item_merchant_slot_pos", label: "Second Item Slot" },
            { key: "merchant_close_button", label: "Sell Menu Close Button" },
            { key: "merchant_name_ocr_pos", label: "Merchant Name OCR Region", isRegion: true },
            { key: "item_name_ocr_pos", label: "Item Name OCR Region", isRegion: true },
        ]
    },
    {
        id: "buff",
        label: "Enable Buff Calibration",
        color: "#ef4444",
        fields: [
            { key: "glitched_menu_button", label: "Menu Button" },
            { key: "glitched_settings_button", label: "Settings Button" },
            { key: "glitched_buff_enable_button", label: "Buff Toggle" },
        ]
    },
    {
        id: "automated",
        label: "Automated Actions Calibration",
        color: "#f59e0b",
        fields: [
            { key: "memory_match_grid_region", label: "Memory Match Grid Region (drag the 5×4 area)", isRegion: true },
            { key: "memory_match_start_button", label: "Memory Match Start Button" },
            { key: "memory_match_start_close_button", label: "Memory Match Start Panel Close (X)" },
            { key: "memory_match_close_button", label: "Memory Match Close Button" },
            { key: "daily_event_check_button", label: "Daily Event Check Button" },
            { key: "daily_event_close_button", label: "Daily Event Pop-up Close Button" },
            { key: "daily_event_popup_region", label: "Daily Event Pop-up OCR Region", isRegion: true },
            { key: "quest_board_ocr_region", label: "Quest Board Quest Name OCR Region", isRegion: true },
            { key: "quest_board_accept_button", label: "Quest Board Accept Button" },
            { key: "quest_board_dismiss_button", label: "Quest Board Dismiss Button" },
            { key: "quest_board_claim_button", label: "Quest Board Claim Button" },
            { key: "quest_board_right_arrow", label: "Quest Board Right Arrow" },
            { key: "quest_board_close_button", label: "Quest Board Close Button" },
            { key: "autoroll_status_region", label: "Auto-Roll Status OCR Region (Auto-roll: ON/OFF)", isRegion: true },
            { key: "autoroll_toggle_button", label: "Auto-Roll Toggle Button" },
        ]
    },
    {
        id: "aura",
        label: "Equip Aura Calibration",
        color: "#ec4899",
        fields: [
            { key: "aura_menu", label: "Aura Menu" },
            { key: "aura_search_bar", label: "Aura Search Bar Calibration (X,Y)" },
            { key: "first_aura_slot_pos", label: "First Aura Slot" },
            { key: "equip_aura_button", label: "Equip Aura Button" },
        ]
    },
    {
        id: "inventory",
        label: "Inventory Click Calibration",
        color: "#22c55e",
        fields: [
            { key: "inventory_menu", label: "Inventory Menu" },
            { key: "items_tab", label: "Items Tab" },
            { key: "search_bar", label: "Search Bar" },
            { key: "first_item_inventory_slot_pos", label: "First Inventory Item Slot" },
            { key: "amount_box", label: "Amount Box" },
            { key: "use_button", label: "Use Button" },
            { key: "inventory_close_button", label: "Inventory Close Button" },
            { key: "reconnect_start_button", label: "Join Button in Sol's RNG" },
            { key: "first_item_slot_ocr_pos", label: "First Item Slot OCR Region", isRegion: true },
        ]
    },
    {
        id: "potion",
        label: "Potion Crafting Calibration",
        color: "#0ea5e9",
        fields: [
            { key: "potion_items_tab", label: "Stella's Items Tab" },
            { key: "potion_search_bar", label: "Stella's Search Bar" },
            { key: "potion_first_potion_slot_pos", label: "First Potion Slot" },
            { key: "potion_recipe_button", label: "Open Recipe Button" },
            { key: "potion_auto_add_button", label: "Auto Add button" },
            { key: "potion_add_everything_button", label: "Add Everything Button (Simple mode)" },
            { key: "potion_add_cancel_button", label: "Add Everything confirmation - Cancel button (Simple mode)" },
            { key: "potion_craft_button", label: "Craft Button (Simple mode)" },
            { key: "potion_auto_state_region", label: "Auto Button State Region (drag over the Auto button, Simple mode)", isRegion: true },
        ]
    },
    {
        id: "jakecraft",
        label: "Jake Craft Calibration",
        color: "#b65d33",
        fields: [
            { key: "jake_dialogue_box", label: "Jake Dialogue Box" },
            { key: "jake_open_button", label: "Open Workshop Button" },
            { key: "jake_gear_tab", label: "Gear Tab" },
            { key: "jake_aura_tab", label: "Aura Tab" },
            { key: "jake_item_tab", label: "Item Tab" },
            { key: "jake_search_bar", label: "Workshop Search Bar" },
            { key: "jake_first_recipe", label: "First Workshop Result" },
            { key: "jake_open_recipe_button", label: "Open Workshop Recipe Button" },
            { key: "jake_add_everything_button", label: "Workshop Add Everything Button" },
            { key: "jake_add_cancel_button", label: "Workshop Add Confirmation Cancel Button" },
            { key: "jake_craft_button", label: "Workshop Craft Button" },
            { key: "jake_workshop_close_button", label: "Close Workshop Button" },
        ],
    },
    ...(BIOME_SELECTOR_VISIBLE ? [{
        id: "biome-selector",
        label: "Biome Selector Calibration",
        color: "#7edbb3",
        fields: [
            { key: "bs_charge_region", label: "BS Charge Region", isRegion: true },
            { key: "bs_drive_list_region", label: "BS Drive List Region", isRegion: true },
            { key: "bs_close_button", label: "BS Close Button" },
            { key: "bs_selected_region", label: "BS Selected Drive Region", isRegion: true },
            { key: "bs_confirm_region", label: "BS Confirmation Region", isRegion: true },
            { key: "bs_confirm_charge_region", label: "BS Ready Text on Confirmation", isRegion: true },
            { key: "bs_confirm_close_button", label: "BS Confirmation Close Button" },
            { key: "bs_confirm_button", label: "BS Confirm Button" },
        ],
    }] : []),
    {
        id: "fishing",
        label: "Fishing Calibration",
        color: "#06b6d4",
        fields: [
            { key: "fishing_bar_region", label: "Fishing Bar Region", isRegion: true },
            { key: "fishing_detect_pixel", label: "Fish Indicator Pixel" },
            { key: "fishing_click_position", label: "Start fishing button" },
            { key: "fishing_start_button_region", label: "Fish button region (optional)", isRegion: true },
            { key: "fishing_midbar_sample_pos", label: "Mid Bar Color Sample" },
            { key: "fishing_close_button_pos", label: "Close Catch Result (X)" },
            { key: "fishing_flarg_dialogue_box", label: "Captain Flarg Dialogue Box" },
            { key: "fishing_shop_open_button", label: "Open Fishing Shop" },
            { key: "fishing_shop_sell_tab", label: "Fishing Shop Sell Tab" },
            { key: "fishing_shop_close_button", label: "Close Fishing Shop" },
            { key: "fishing_shop_first_fish", label: "First Fish In Shop" },
            { key: "fishing_shop_sell_all_button", label: "Sell All Button" },
            { key: "fishing_confirm_sell_all_button", label: "Confirm Sell All Button" },
        ]
    }
];

const OVERVIEW_COLORS: Record<string, string> = {
    movements: "#ffd166", quest: "#fca5a5", merchant: "#c4a0ff", buff: "#ff7d73",
    automated: "#ffad66", aura: "#ff9ed8", inventory: "#8ef4a7",
    potion: "#9bbcff", jakecraft: "#e5d384", fishing: "#6de9ff", eden: "#d0f58a",
};

const EXTRA_OVERVIEW_FIELDS = [
    { key: "eden_contract_button", label: "Eden Contract Button", group: "eden" },
    { key: "eden_contract_extra1_button", label: "Eden Extra Contract Button 1", group: "eden" },
    { key: "eden_contract_extra2_button", label: "Eden Extra Contract Button 2", group: "eden" },
    { key: "quest_board_open_button", label: "Quest Board Open Button", group: "automated" },
    { key: "potion_auto_button", label: "Potion Auto Button", group: "potion" },
    { key: "merchant_close_button_pos", label: "Merchant Close Position", group: "merchant" },
];

const WORKBENCH_GROUPS: CalibrationGroup[] = [
    ...CALIBRATION_GROUPS.flatMap(group => group.id === "fishing" ? [
        { ...group, label: "Fishing", fields: group.fields.filter(field => !/^fishing_(shop_|flarg_|confirm_)/.test(field.key)) },
        { ...group, id: "fishsales", label: "Fish sales", fields: group.fields.filter(field => /^fishing_(shop_|flarg_|confirm_)/.test(field.key)) },
    ] : [group]),
    { id: "eden", label: "Eden", color: OVERVIEW_COLORS.eden, fields: EXTRA_OVERVIEW_FIELDS.filter(field => field.group === "eden") },
].map(group => ({ ...group, fields: [...group.fields, ...EXTRA_OVERVIEW_FIELDS.filter(field =>
    field.group === group.id && group.id !== "eden" && !group.fields.some(existing => existing.key === field.key))] }));

export const FIELD_HINTS: Record<string, string> = {
    bs_charge_region: "Outline the entire visible charge and cooldown text in Biome Selector.",
    bs_drive_list_region: "Outline the visible list of Drives inside Biome Selector.",
    bs_selected_region: "Include both You have selected and the Drive name below it.",
    bs_confirm_region: "Outline only the question Are you sure?",
    bs_confirm_charge_region: "Outline the ready message at the bottom of the confirmation panel.",
    bs_close_button: "Select the X on the Drive list.",
    bs_confirm_close_button: "Select the X on the confirmation panel.",
    bs_confirm_button: "Select the center of the confirmation button.",
    fishing_click_position: "Open the fishing panel and select the center of Fish.",
    fishing_start_button_region: "If Fish is missed at your window size, outline the entire Fish button. Keep the click point inside.",
    fishing_bar_region: "Draw a rectangle around the entire upper fishing bar.",
    fishing_midbar_sample_pos: "Pick a solid spot inside that bar, away from the timer.",
    fishing_detect_pixel: "Select a point on the visible bite indicator.",
    fishing_close_button_pos: "With a catch result open, select its X.",
    fishing_confirm_sell_all_button: "Open Sell All and select the center of the green Sell in the confirmation.",
    fishing_shop_sell_all_button: "Select Sell All in the shop, not Sell in the confirmation.",
    merchant_leave_button: "Open the merchant dialogue and select the center of the red Leave button, not the shop X.",
    item_name_ocr_pos: "Include the full item title, with room for longer names. Leave out the description.",
    fishing_shop_sell_tab: "Select the Sell tab at the top of the fishing shop.",
};

const CHECKABLE = new Set(["fishing_click_position", "fishing_confirm_sell_all_button"]);
const PROBE_TEXT: Record<string, string> = {
    recognized: "Recognized in this frame",
    not_recognized: "Button not recognized in this frame",
    outside: "Point or recognition area is outside Roblox",
    invalid: "Set a point first",
    unavailable: "Could not read the Roblox window",
    running: "Stop the macro before checking",
};
const STATE_TEXT: Record<string, string> = {unset: "Not set", outside: "Outside Roblox", inside: "Inside Roblox", saved: "Saved, not checked"};
const SOURCE_TEXT: Record<string, string> = {preset: "Preset value", manual: "Manually marked", imported: "Loaded from a profile", unknown: "Origin not recorded"};

const MOUSE_ACTION_REQUIREMENTS: MouseActionRequirement[] = [
    { page: "Fishing", feature: "Fishing Mode Core Loop", calibrations: ["Fishing Calibration"] },
    { page: "Fishing", feature: "Fishing Auto Sell", calibrations: ["Fishing Calibration"] },
    { page: "Fishing", feature: "Fishing Auto Merchant Every X Fish", calibrations: ["Inventory Click Calibration", "Merchant Calibrations"] },
    { page: "Fishing", feature: "Fishing Merchant Chat OCR", calibrations: ["Movements Calibration"] },
    { page: "Fishing", feature: "Fishing BR/SC Every X Fish", calibrations: ["Inventory Click Calibration"] },
    ...(BIOME_SELECTOR_VISIBLE ? [{ page: "Fishing", feature: "Fishing BS Every X Fish", calibrations: ["Inventory Click Calibration", "Biome Selector Calibration"] }] : []),

    { page: "Merchant", feature: "Auto Merchant Teleporter", calibrations: ["Inventory Click Calibration", "Merchant Calibrations"] },
    { page: "Merchant", feature: "Merchant Chat OCR", calibrations: ["Movements Calibration"] },
    { page: "Merchant", feature: "Auto Merchant in Limbo", calibrations: ["Inventory Click Calibration", "Merchant Calibrations"] },

    { page: "Misc", feature: "Biome Randomizer (BR)", calibrations: ["Inventory Click Calibration"] },
    { page: "Misc", feature: "Strange Controller (SC)", calibrations: ["Inventory Click Calibration"] },
    ...(BIOME_SELECTOR_VISIBLE ? [{ page: "Misc", feature: "Biome Selector (BS)", calibrations: ["Inventory Click Calibration", "Biome Selector Calibration"] }] : []),
    { page: "Auto Pop Buff", feature: "Auto Pop Buffs", calibrations: ["Inventory Click Calibration"] },
    { page: "Misc", feature: "Auto Reconnect (Join Button in Sol's RNG)", calibrations: ["Inventory Click Calibration"] },
    { page: "Misc", feature: "Periodical Aura Screenshot", calibrations: ["Equip Aura Calibration", "Inventory Click Calibration"] },
    { page: "Misc", feature: "Periodical Inventory Screenshot", calibrations: ["Inventory Click Calibration"] },
    { page: "Misc", feature: "Auto Claim Daily Quests", calibrations: ["Quest Claim Calibration"] },
    { page: "Misc", feature: "OCR Failsafe", calibrations: ["Inventory Click Calibration"] },

    { page: "Other Features", feature: "Enable Buff in Glitched/Dreamspace", calibrations: ["Enable Buff Calibration"] },
    { page: "Other Features", feature: "Teleport Back to Limbo", calibrations: ["Inventory Click Calibration"] },

    { page: "Movements", feature: "Auto Complete Basic Obby", calibrations: ["Movements Calibration"] },
    { page: "Movements", feature: "Use Float Aura", calibrations: ["Equip Aura Calibration", "Inventory Click Calibration"] },

    { page: "Potion Craft", feature: "Potion Auto Craft / Switching", calibrations: ["Potion Crafting Calibration"] },
    { page: "Auto Jake Craft", feature: "Jake's Workshop", calibrations: ["Jake Craft Calibration"] },

    { page: "Remote", feature: "Remote check_merchant command", calibrations: ["Inventory Click Calibration", "Merchant Calibrations"] },
    { page: "Remote", feature: "Remote use item command", calibrations: ["Inventory Click Calibration"] },
];

// Helper component for coordinate inputs
export function CoordInput({ label, value, onChange, isRegion = false, onCalibrate, disabled }: {
    label: string,
    value: number[],
    onChange: (val: number[]) => void,
    isRegion?: boolean,
    onCalibrate?: () => void;
    disabled?: boolean;
}) {
    const t = useT();
    const vals = value || (isRegion ? [0, 0, 0, 0] : [0, 0]);

    const coordinate = (idx: number) => (
        <input key={vals[idx]} className="coord-input" type="number" disabled={disabled} aria-label={["X", "Y", "W", "H"][idx]} defaultValue={vals[idx]}
            onKeyDown={event => { if (event.key === "Enter") event.currentTarget.blur(); }}
            onBlur={event => {
                const input = event.currentTarget;
                const num = Math.trunc(input.valueAsNumber);
                if (!Number.isFinite(num) || num === vals[idx]) {
                    input.value = String(vals[idx]);
                    return;
                }
                const next = [...vals];
                next[idx] = num;
                onChange(next);
            }} />
    );

    return (
        <div className="coord-input-group" style={{ marginBottom: "12px" }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "8px" }}>
                <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                    <label style={{ fontSize: "13px", color: "var(--text-secondary)", fontWeight: 500 }}>
                        {label}
                    </label>
                </div>
{onCalibrate && <button
                    className="btn btn-sm"
                    onClick={onCalibrate} disabled={disabled}
                >
                    {t(isRegion ? "Mark a region" : "Mark a point")}
                </button>}
            </div>
            <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
                {/* X */}
                <div className="coord-box">
                    <span className="coord-label">X</span>
                    {coordinate(0)}
                </div>
                {/* Y */}
                <div className="coord-box">
                    <span className="coord-label">Y</span>
                    {coordinate(1)}
                </div>
                {/* W/H if region */}
                {isRegion && (
                    <>
                        <div className="coord-box">
                            <span className="coord-label">W</span>
                            {coordinate(2)}
                        </div>
                        <div className="coord-box">
                            <span className="coord-label">H</span>
                            {coordinate(3)}
                        </div>
                    </>
                )}
            </div>
        </div>
    );
}

export default function CalibrationPage() {
    const t = useT();
    const { config, refreshConfig, saveCalibration, error } = useConfig();
    const [expandedSection, setExpandedSection] = useState<string | null>(null);
    const [showRequirements, setShowRequirements] = useState(false);
    const [presets, setPresets] = useState<any[]>([]);
    const [selectedRes, setSelectedRes] = useState("1920x1080");
    const [selectedScale, setSelectedScale] = useState("100%");
    const [selectedMode, setSelectedMode] = useState("Fullscreen");
    const [workbench, setWorkbench] = useState<Workbench>();
    const [savedPresets, setSavedPresets] = useState<Saved[]>([]);
    const [selectedSaved, setSelectedSaved] = useState("");
    const [view, setView] = useState("suggested");
    const [showNumbers, setShowNumbers] = useState(false);
    const [saveOnlyShown, setSaveOnlyShown] = useState(false);
    const [review, setReview] = useState<Review>();
    const [pending, setPending] = useState(false);
    const [checked, setChecked] = useState<Record<string, { status: string; signature: string }>>({});
    const [showBuiltIn, setShowBuiltIn] = useState(false);
    const [calibrationName, setCalibrationName] = useState("");
    const [calibrationStatus, setCalibrationStatus] = useState("");
    const [overviewStatus, setOverviewStatus] = useState("");


    const api = window.pywebview?.api as unknown as WorkbenchApi | undefined;
    const cfg = (config ?? {}) as Record<string, unknown>;
    const suggested = new Set<string>();
    const enableGroup = (enabled: boolean, ...ids: string[]) => { if (enabled) ids.forEach(id => suggested.add(id)); };
    enableGroup(!!(cfg.fishing_mode || cfg.fishing_on_spot), "fishing");
    enableGroup(!!(cfg.fishing_mode && cfg.fishing_enable_selling && !cfg.fishing_on_spot), "fishsales");
    enableGroup(!!(cfg.fishing_mode && !cfg.fishing_on_spot), "movements");
    enableGroup(!!(cfg.merchant_teleporter || cfg.fishing_use_merchant_every_x_fish), "merchant", "inventory");
    enableGroup(!!cfg.fishing_use_br_sc_every_x_fish, "inventory");
    enableGroup(BIOME_SELECTOR_VISIBLE && !!(cfg.biome_selector || cfg.fishing_use_bs_every_x_fish), "biome-selector", "inventory");
    enableGroup(!!cfg.fishing_equip_aura_before_movement, "aura", "inventory");
    enableGroup(!!(cfg.enable_potion_crafting || cfg.enable_potion_switching), "potion");
    enableGroup(!!cfg.enable_jake_craft, "jakecraft");
    enableGroup(!!cfg.auto_reconnect, "inventory");
    const visibleGroups = WORKBENCH_GROUPS.filter(group => view === "all" ||
        (view === "suggested" ? suggested.has(group.id) : group.id === view));
    const formatRect = (rect?: number[] | null) => rect ? rect[2] + " × " + rect[3] + " px · X " + rect[0] + ", Y " + rect[1] : "—";

    const refreshWorkbench = async () => {
        if (api?.get_calibration_workbench) setWorkbench(await api.get_calibration_workbench());
    };

    const refreshSaved = async () => {
        if (api?.list_calibrations) setSavedPresets((await api.list_calibrations()).profiles ?? []);
    };

    useEffect(() => {
        let cancelled = false;
        if (api?.get_calibration_workbench) {
            api.get_calibration_workbench().then(data => { if (!cancelled) setWorkbench(data); }).catch(() => undefined);
        }
        return () => { cancelled = true; };
    }, [api, config]);

    useEffect(() => {
        if (!api?.list_calibrations) return;
        let cancelled = false;
        api.list_calibrations().then(data => { if (!cancelled) setSavedPresets(data.profiles ?? []); }).catch(() => undefined);
        return () => { cancelled = true; };
    }, [api]);

    const showCalibrationOverview = async (filtered = false) => {
        setOverviewStatus("");
        try {
            const fields = (filtered ? visibleGroups : WORKBENCH_GROUPS).flatMap(group => group.fields.map(field => ({
                key: field.key, label: t(field.label), color: OVERVIEW_COLORS[group.id] ?? group.color,
            })));
            const result = await api?.display_calibration_overview(
                fields, t("Hover to identify a marker. Click anywhere or press Esc to close."), filtered,
            );
            if (!result?.success) {
                setOverviewStatus(result?.reason === "empty" ? t("No calibrated coordinates to show.")
                    : result?.reason === "running" ? t("Stop the macro before opening the coordinate overview.")
                    : t("Could not open the coordinate overview."));
            }
        } catch {
            setOverviewStatus(t("Could not open the coordinate overview."));
        }
    };

    const failure = (result?: Result) => {
        const messages: Record<string, string> = {
            running: "Stop the macro before changing calibrations", exists: "That preset name is already in use",
            window: "Open or restore Roblox, then refresh.",
            name: "Enter a valid preset name", invalid: "Invalid or unsupported calibration file",
            stale: "Calibrations changed. Open the preview again.",
        };
        const message = t(messages[result?.reason ?? ""] ?? "Calibration action failed");
        return result?.validation_errors?.length ? message + ": " + result.validation_errors.join("; ") : message;
    };

    const runCalibrationAction = async (action: () => Promise<void>) => {
        if (pending) return;
        setPending(true);
        setCalibrationStatus("");
        try { await action(); }
        catch { setCalibrationStatus(t("Calibration action failed")); }
        finally { setPending(false); }
    };

    const exportCalibrationFile = () => runCalibrationAction(async () => {
        const result = await api?.export_calibration_file(calibrationName.trim());
        setCalibrationStatus(t(result?.success ? "Calibration file exported" : "File not exported"));
    });

    const reviewChange = (kind: ReviewKind, value?: unknown) => runCalibrationAction(async () => {
        const result = await api?.review_calibration_change(kind, value);
        if (result?.success) setReview(result);
        else if (result?.reason !== "cancelled") setCalibrationStatus(failure(result));
    });

    const applyReview = () => runCalibrationAction(async () => {
        if (!review) return;
        const result = await api?.confirm_calibration_change(review.token);
        setReview(undefined);
        if (!result?.success) { setCalibrationStatus(failure(result)); return; }
        setChecked({});
        await Promise.all([refreshConfig(), refreshSaved(), refreshWorkbench()]);
        setCalibrationStatus(t(review.kind === "undo" ? "Previous calibration restored" : "Calibration applied"));
    });

    const saveNamed = () => runCalibrationAction(async () => {
        const result = await api?.save_named_calibration(calibrationName.trim(), saveOnlyShown ? [...new Set(visibleGroups.flatMap(group => group.fields.map(field => field.key)))] : undefined);
        if (!result?.success) { setCalibrationStatus(failure(result)); return; }
        await refreshSaved();
        setSelectedSaved(result.name ?? "");
        setCalibrationStatus(t("Preset saved"));
    });

    const startCalibration = (key: string, isRegion: boolean) => runCalibrationAction(async () => {
        const result = await window.pywebview?.api.create_calibration_window(key, isRegion ? "region" : "point") as Result | undefined;
        if (result?.success === false) setCalibrationStatus(failure(result));
    });

    const signature = (key: string) => JSON.stringify([cfg[key], cfg.fishing_start_button_region, workbench?.rect]);
    const probe = (key: string) => runCalibrationAction(async () => {
        const at = signature(key);
        const result = await api?.check_calibrated_button(key);
        setChecked(old => ({ ...old, [key]: { status: result?.status ?? "unavailable", signature: at } }));
    });

    // CSS for compact inputs
    const styles = `
        .coord-box { display: flex; align-items: center; background: var(--bg-input); border: 1px solid var(--border); border-radius: 4px; overflow: hidden; }
        .coord-label { padding: 0 6px; font-size: 11px; color: var(--text-muted); background: rgba(255,255,255,0.05); border-right: 1px solid var(--border); height: 100%; display: flex; align-items: center; }
        .coord-input { border: none; background: transparent; color: var(--text-primary); padding: 4px; width: 45px; font-size: 12px; outline: none; text-align: center; }
        .coord-input::-webkit-inner-spin-button { -webkit-appearance: none; margin: 0; }
    `;


    useEffect(() => {
        let cancelled = false;
        setPresets([...BUILTIN_CALIBRATION_PRESETS] as any[]);
        fetch("https://cdn.jsdelivr.net/gh/MiraxKito/EndSol-Macro@main/assets/macro_calibs_preset.json")
            .then(res => res.ok ? res.json() : Promise.reject(new Error(String(res.status))))
            .then(data => {
                if (!cancelled && data && Array.isArray(data.presets)) {
                    const local = [...BUILTIN_CALIBRATION_PRESETS] as any[];
                    const merged = [...local, ...data.presets.filter((remote: any) => !local.some((item: any) => item.resolution === remote.resolution && item.scale === remote.scale && item.mode === remote.mode))];
                    setPresets(merged);
                }
            })
            .catch(err => console.warn("Remote calibration presets unavailable; using built-in presets", err));
        return () => { cancelled = true; };
    }, []);

    useEffect(() => {
        if (!config) return;
        setSelectedRes(String((config as any).calibration_preset_resolution || "1920x1080"));
        setSelectedScale(String((config as any).calibration_preset_scale || "100%"));
        const storedMode = String((config as any).calibration_preset_mode || "Fullscreen");
        setSelectedMode(storedMode === "Windowed" && (config as any)._calibration_reference_rect?.[3] === 1009
            ? "Windowed:1009" : storedMode);
    }, [config?.calibration_preset_resolution, config?.calibration_preset_scale, config?.calibration_preset_mode, config?._calibration_reference_rect?.[3]]);

    if (error) return <div style={{ padding: "20px", color: "red" }}>Error: {error}</div>;
    if (!config) return <div style={{ padding: "20px" }}>Loading...</div>;

    const updateConfig = async (key: string, value: number[]) => {
        try {
            await saveCalibration(key, value);
        } catch (reason) {
            setCalibrationStatus(String(reason));
        }
    };

    const toggleSection = (section: string) => {
        setExpandedSection(expandedSection === section ? null : section);
    };


    const modeId = (p: any) => p.mode === "Windowed" && p.client_rect?.[2] === 1920
        && p.client_rect?.[3] === 1009 ? "Windowed:1009" : p.mode;
    const modeLabel = (id: string) => id === "Windowed:1009" ? t("Windowed (Windows 11 · 1920×1009, 48 px taskbar)")
        : id === "Windowed" && selectedRes === "1920x1080" && selectedScale === "100%" ? t("Windowed (1920×1017, 40 px taskbar)") : t(id);
    const uniqueResolutions = Array.from(new Set(presets.map(p => p.resolution)));
    const availableScales = Array.from(new Set(presets.filter(p => p.resolution === selectedRes).map(p => p.scale)));
    const availableModes = Array.from(new Set(presets.filter(p => p.resolution === selectedRes && p.scale === selectedScale).map(modeId)));

    const handleApplyClick = () => {
        const preset = presets.find(p => p.resolution === selectedRes && p.scale === selectedScale && modeId(p) === selectedMode);
        if (!preset || !preset.calibrations) {
            setCalibrationStatus(t("Choose a resolution, scale and window mode."));
            return;
        }
        void reviewChange("preset", preset);
    };

    return (
        <>
            <style>{styles}</style>

            {review && (
                <div className="biome-confirm-overlay" onClick={() => !pending && setReview(undefined)}>
                    <div className="biome-confirm-modal" role="dialog" aria-modal="true"
                        aria-label={t("Review calibration changes")} onClick={e => e.stopPropagation()}>
                        <h3 className="biome-confirm-title">{t("Review calibration changes")}</h3>
                        <p>{t("Preset window")}: {formatRect(review.client_rect)} {review.scale || ""} {review.mode ? t(review.mode) : ""}</p>
                        {review.match !== "same" && <p className="form-hint">{t(review.match === "different"
                            ? "The preset window differs from the current Roblox window."
                            : "The window match cannot be verified.")}</p>}
                        <p>{t("Will change")}: {review.changed.length} · {t("Not supplied, kept as is")}: {review.untouched}</p>
                        {review.outside.length > 0 && <p role="status">{t("Outside the current window")}: {review.outside.length}</p>}
                        {WORKBENCH_GROUPS.filter(group => group.fields.some(field => review.changed.includes(field.key))).map(group => (
                            <p key={group.id} className="form-hint">{t(group.label)}: {group.fields.filter(field => review.changed.includes(field.key)).length}</p>
                        ))}
                        <p className="form-hint">{t("Coordinates will not be scaled. The previous calibration is saved as a backup.")}</p>
                        <div className="biome-confirm-buttons">
                            <button className="biome-confirm-btn confirm" disabled={pending} onClick={applyReview}>{t(review.kind === "undo" ? "Restore previous calibration" : "Apply calibration")}</button>
                            <button className="biome-confirm-btn cancel" disabled={pending} onClick={() => setReview(undefined)}>{t("Cancel")}</button>
                        </div>
                    </div>
                </div>
            )}

            <div className="page-header">
                <h2>{t("Macro Calibrations")}</h2>
                <p>{t("Mark points and regions for the features you use.")}</p>
                <button className="btn btn-sm" type="button" onClick={() => showCalibrationOverview()} style={{ marginTop: 8 }}>
                    {t("Show all coordinates")}
                </button>
                {overviewStatus && <div role="status" className="form-hint">{overviewStatus}</div>}
            </div>

            <div className="card">
                <div className="card-header"><div>
                    <h3>{t("Current Roblox window")}</h3>
                    <p>{workbench?.rect ? [formatRect(workbench.rect), workbench.monitor ? t("Monitor") + " " + workbench.monitor : "",
                        workbench.scale, workbench.mode ? t(workbench.mode) : ""].filter(Boolean).join(" · ") : t("Open or restore Roblox, then refresh.")}</p>
                </div></div>
                <p className="form-hint">{t("Saved calibration area")}: {formatRect(workbench?.reference)}</p>
                {workbench?.preset?.source === "preset" && <p className="form-hint">{t("Applied preset")}: {[workbench.preset.resolution,
                    workbench.preset.scale, workbench.preset.mode ? t(workbench.preset.mode) : ""].filter(Boolean).join(" · ")}</p>}
                {workbench?.match === "different" && <p role="status">{t("The preset window differs from the current Roblox window.")}</p>}
                <button className="btn btn-sm" type="button" onClick={() => runCalibrationAction(refreshWorkbench)} disabled={pending}>{t("Refresh window info")}</button>
            </div>

            {/* Mouse Action Requirements Section*/}
            <div className="card" style={{ padding: "0", marginBottom: "16px" }}>
                <div
                    className="card-header"
                    style={{
                        padding: "16px",
                        cursor: "pointer",
                        borderBottom: showRequirements ? "1px solid var(--border-color)" : "none"
                    }}
                    onClick={() => setShowRequirements(!showRequirements)}
                >
                    <div className="card-icon">🧭</div>
                    <div style={{ flex: 1 }}>
                        <h3>{t("Mouse Action Calibration Requirements")}</h3>
                        <p>Feature-to-calibration tracking for actions that use mouse inputs</p>
                    </div>
                    <div>{showRequirements ? "▲" : "▼"}</div>
                </div>

                {showRequirements && (
                    <div style={{ padding: "16px" }}>
                        <div className="form-hint" style={{ marginBottom: "8px" }}>
                            Note: Features using OCR failsafe also require calibrating First Item Slot OCR Region under Inventory Click Calibration.
                        </div>
                        <div style={{ display: "grid", gap: "8px" }}>
                            {MOUSE_ACTION_REQUIREMENTS.map((item) => (
                                <div
                                    key={item.feature}
                                    style={{
                                        display: "grid",
                                        gridTemplateColumns: "120px 1fr 1fr",
                                        gap: "10px",
                                        alignItems: "center",
                                        padding: "8px 10px",
                                        border: "1px solid var(--border-color)",
                                        borderRadius: "6px",
                                        background: "rgba(255,255,255,0.02)"
                                    }}
                                >
                                    <div style={{ fontSize: "12px", color: "var(--text-muted)" }}>{item.page}</div>
                                    <div style={{ fontSize: "13px", color: "var(--text-primary)" }}>{item.feature}</div>
                                    <div style={{ fontSize: "12px", color: "var(--text-secondary)" }}>
                                        {item.calibrations.join(" + ")}
                                    </div>
                                </div>
                            ))}
                        </div>
                    </div>
                )}
            </div>

            <div className="card" style={{ marginBottom: "16px" }}>
                <div className="card-header"><div><h3>{t("My calibration presets")}</h3>
                    <p>{t("Save the current points and regions under a name. Import does not apply anything before confirmation.")}</p></div></div>
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                    <input className="form-input" value={calibrationName} onChange={e => setCalibrationName(e.target.value)}
                        placeholder={t("Preset name")} aria-label={t("Preset name")} style={{ flex: "1 1 185px" }} />
                    <button className="btn btn-accent" disabled={pending || !calibrationName.trim() || (saveOnlyShown && !visibleGroups.length)} onClick={saveNamed}>{t("Save as preset")}</button>
                    <button className="btn" disabled={pending} onClick={exportCalibrationFile}>{t("Export calibration file")}</button>
                </div>
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 8 }}>
                    <select className="form-input" aria-label={t("Saved presets")} value={selectedSaved}
                        style={{ flex: "1 1 185px" }} onChange={e => setSelectedSaved(e.target.value)}>
                        <option value="">{t("Saved presets")}</option>
                        {savedPresets.filter(p => !p.name.startsWith("_")).map(p => <option key={p.name} value={p.name} disabled={!p.valid}>{p.name}</option>)}
                    </select>
                    <button className="btn" disabled={pending || !selectedSaved} onClick={() => reviewChange("saved", selectedSaved)}>{t("Preview preset")}</button>
                    <button className="btn" disabled={pending} onClick={() => reviewChange("import")}>{t("Import calibration file")}</button>
                    {savedPresets.some(p => p.name === "_backup_latest" && p.valid) && <button className="btn" disabled={pending}
                        onClick={() => reviewChange("undo")}>{t("Restore previous calibration")}</button>}
                </div>
                <label style={{ display: "block", marginTop: 8 }}><input type="checkbox" checked={saveOnlyShown}
                    onChange={event => setSaveOnlyShown(event.target.checked)} /> {t("Save only the shown features")}</label>
                {calibrationStatus && <p className="form-hint" role="status">{calibrationStatus}</p>}
            </div>

            <button type="button" className="btn btn-sm" style={{ alignSelf: "flex-start", marginBottom: 8 }}
                onClick={() => setShowBuiltIn(!showBuiltIn)} aria-expanded={showBuiltIn}>{t("Built-in calibration presets")}</button>
            {showBuiltIn && <div className="card" style={{ marginBottom: "16px" }}>
                <div className="card-header">
                    <div className="card-icon">⚡</div>
                    <div style={{ flex: 1 }}>
                        <h3>{t("Built-in calibration presets")}</h3>
                        <p>{t("Coordinates are used as saved. Choose a preset that matches your Roblox window or calibrate it manually.")}</p>
                    </div>
                </div>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr auto", gap: "10px", alignItems: "end", marginTop: "12px" }}>
                    <div>
                        <label style={{ display: "block", fontSize: "11px", color: "var(--text-muted)", marginBottom: "4px", letterSpacing: "0.5px" }}>RESOLUTION</label>
                        <select
                            className="form-input"
                            style={{ width: "100%", cursor: "pointer" }}
                            value={selectedRes}
                            onChange={(e) => {
                                setSelectedRes(e.target.value);
                                setSelectedScale("");
                                setSelectedMode("");
                            }}
                        >
                            <option value="">Select Resolution</option>
                            {uniqueResolutions.map((res: any) => (
                                <option key={res} value={res}>{res}</option>
                            ))}
                        </select>
                    </div>

                    <div>
                        <label style={{ display: "block", fontSize: "11px", color: "var(--text-muted)", marginBottom: "4px", letterSpacing: "0.5px" }}>DISPLAY SCALE</label>
                        <select
                            className="form-input"
                            style={{ width: "100%", cursor: selectedRes ? "pointer" : "not-allowed", opacity: selectedRes ? 1 : 0.5 }}
                            value={selectedScale}
                            onChange={(e) => {
                                setSelectedScale(e.target.value);
                                setSelectedMode("");
                            }}
                            disabled={!selectedRes}
                        >
                            <option value="">Select Scale</option>
                            {availableScales.map((scale: any) => (
                                <option key={scale} value={scale}>{scale}</option>
                            ))}
                        </select>
                    </div>

                    <div>
                        <label style={{ display: "block", fontSize: "11px", color: "var(--text-muted)", marginBottom: "4px", letterSpacing: "0.5px" }}>WINDOW MODE</label>
                        <select
                            className="form-input"
                            style={{ width: "100%", cursor: selectedScale ? "pointer" : "not-allowed", opacity: selectedScale ? 1 : 0.5 }}
                            value={selectedMode}
                            onChange={(e) => setSelectedMode(e.target.value)}
                            disabled={!selectedScale}
                        >
                            <option value="">Select Mode</option>
                            {availableModes.map((mode: any) => (
                                <option key={mode} value={mode}>{modeLabel(mode)}</option>
                            ))}
                        </select>
                    </div>

                    <button
                        className="btn btn-accent"
                        onClick={handleApplyClick}
                        disabled={pending || !selectedRes || !selectedScale || !selectedMode}
                        style={{ height: "36px", whiteSpace: "nowrap" }}
                    >
                        {t("Preview preset")}
                    </button>
                </div>
                {presets.length === 0 && (
                    <div style={{ color: "var(--text-muted)", fontSize: "12px", marginTop: "8px" }}>
                        Presets not found on github or failed to fetch.
                    </div>
                )}
            </div>}

            <div className="card">
                <div className="card-header"><div><h3>{t("Calibrate my features")}</h3>
                    <p>{t("Show only the features you want to configure. Unset points can be finished later.")}</p></div></div>
                <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                    <select className="form-input" aria-label={t("Calibrate my features")} value={view}
                        onChange={e => { setView(e.target.value); setExpandedSection(e.target.value); }}>
                        <option value="suggested">{t("Suggested from your settings")}</option>
                        <option value="all">{t("All calibration groups")}</option>
                        {WORKBENCH_GROUPS.map(group => <option key={group.id} value={group.id}>{t(group.label)}</option>)}
                    </select>
                    <button className="btn btn-sm" disabled={!visibleGroups.length} onClick={() => showCalibrationOverview(true)}>{t("Show selected coordinates")}</button>
                    <label><input type="checkbox" checked={showNumbers} onChange={e => setShowNumbers(e.target.checked)} /> {t("Show X / Y / W / H")}</label>
                </div>
                {!visibleGroups.length && <p className="form-hint">{t("Choose a feature above, or show all groups.")}</p>}
            </div>

            <div style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
                {visibleGroups.map((group) => (
                    <div key={group.id} className="card" style={{ padding: "0" }}>
                        <div
                            className="card-header"
                            style={{
                                padding: "16px",
                                cursor: "pointer",
                                borderBottom: expandedSection === group.id ? "1px solid var(--border-color)" : "none"
                            }}
                            role="button" tabIndex={0} aria-expanded={expandedSection === group.id}
                            onKeyDown={event => {
                                if (event.key === "Enter" || event.key === " ") { event.preventDefault(); toggleSection(group.id); }
                            }}
                            onClick={() => toggleSection(group.id)}
                        >
                            <div className="card-icon" style={{ borderColor: group.color }}>🎯</div>
                            <div style={{ flex: 1 }}>
                                <h3 style={{ color: group.color }}>{t(group.label)}</h3>
                                <p>{group.fields.filter(field => workbench?.states[field.key] === "unset").length} {t("not set")}</p>
                            </div>
                            <div>{expandedSection === group.id ? "▲" : "▼"}</div>
                        </div>

                        {expandedSection === group.id && (
                            <div style={{ padding: "16px", background: "rgba(0,0,0,0.2)" }}>
                                {group.id === "fishing" && (
                                    <p style={{ margin: "0 0 12px", color: "var(--text-secondary)" }}>
                                        {t("Select the full upper bar for Fishing Bar Region. Place Mid Bar Color Sample inside that bar, on a solid color away from the timer text.")}
                                    </p>
                                )}
                                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 255px), 1fr))", gap: 12 }}>
                                    {group.fields.map(field => {
                                        const check = checked[field.key];
                                        const result = check?.signature === signature(field.key) ? check.status : "";
                                        const hint = FIELD_HINTS[field.key] ?? (field.isRegion ? "Draw around the relevant part of Roblox." : "Select the center of the control in Roblox.");
                                        return <div key={field.key}>
                                            {showNumbers ? <CoordInput label={t(field.label)} value={config[field.key]}
                                                onChange={val => updateConfig(field.key, val)} isRegion={field.isRegion}
                                                onCalibrate={() => startCalibration(field.key, !!field.isRegion)} disabled={pending || workbench?.editable === false} /> : <>
                                                <strong>{t(field.label)}</strong>
                                                <p className="form-hint">{t(hint)}</p>
                                                <button className="btn btn-sm" type="button" disabled={pending || workbench?.editable === false}
                                                    onClick={() => startCalibration(field.key, !!field.isRegion)}>{t(field.isRegion ? "Mark a region" : "Mark a point")}</button>
                                            </>}
                                            {field.key === "fishing_start_button_region" && workbench?.states[field.key] !== "unset" &&
                                                <button className="btn btn-sm" type="button" disabled={pending || workbench?.editable === false}
                                                    onClick={() => updateConfig(field.key, [0, 0, 0, 0])}>{t("Use standard Fish region")}</button>}
                                            {CHECKABLE.has(field.key) && <button className="btn btn-sm" type="button" disabled={pending || workbench?.editable === false}
                                                onClick={() => probe(field.key)}>{t("Check without clicking")}</button>}
                                            <p className="form-hint" role="status">{result ? t(PROBE_TEXT[result] ?? "Could not read the Roblox window") :
                                                [STATE_TEXT[workbench?.states[field.key] ?? ""], SOURCE_TEXT[workbench?.sources[field.key] ?? ""]]
                                                    .filter(Boolean).map(label => t(label)).join(" · ")}</p>
                                        </div>;
                                    })}
                                </div>
                            </div>
                        )}
                    </div>
                ))}
            </div>
        </>
    );
}
