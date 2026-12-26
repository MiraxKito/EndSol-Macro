import { isLinuxDesktop } from "../utils/desktop";
import { useConfig } from "../contexts/ConfigContext";
import ToggleSwitch from "../components/ToggleSwitch";
import { useState } from "react";
import { useT } from "../i18n";

interface MerchantItem {
    name: string;
    enabled: boolean;
    amount: number;

    buyAll: boolean;
}

function parseItems(source: unknown, defaults: string[] = []): MerchantItem[] {
    const saved = source && typeof source === "object" ? Object.entries(source) : [];
    const items = new Map<string, MerchantItem>();
    for (const [name, raw] of saved) {
        if (!Array.isArray(raw)) continue;
        items.set(name, { name, enabled: !!raw[0], amount: Math.max(1, Number(raw[1]) || 1),
            buyAll: !!raw[3] });
    }
    for (const name of defaults) {
        if (!items.has(name)) items.set(name, { name, enabled: false, amount: 1, buyAll: false });
    }
    return [...items.values()];
}

function ItemTable({ items, onChange, accent }: {
    items: MerchantItem[];
    onChange: (item: MerchantItem) => void;
    accent: string;
}) {
    const t = useT();

    return (
        <div className="item-table">
            <div className="item-table-header">
                <span className="item-col-name">Item Name</span>
                <span className="item-col-amount">Amount</span>
                <span style={{ width: "70px", textAlign: "center", fontSize: "12px" }}>Buy All</span>
            </div>
            {items.map(item => (
                <div key={item.name} className={`item-table-row ${item.enabled ? "item-row-active" : ""}`}>
                    <label className="item-col-name item-checkbox-label">
                        <input
                            type="checkbox"
                            checked={item.enabled}
                            onChange={() => onChange({ ...item, enabled: !item.enabled })}
                            className="item-checkbox"
                            style={{ accentColor: accent }}
                        />
                        <span>{item.name}</span>
                    </label>
                    {item.enabled && <>
                        {item.buyAll ? <span className="item-col-amount">{t("Max")}</span> : <input
                            type="number"
                            className="item-amount-input"
                            aria-label={item.name + ": " + t("Amount")}
                            key={item.amount}
                            defaultValue={item.amount}
                            min={1}
                            onKeyDown={e => { if (e.key === "Enter") e.currentTarget.blur(); }}
                            onBlur={e => {
                                const amount = Math.max(1, Math.floor(e.currentTarget.valueAsNumber || item.amount));
                                e.currentTarget.value = String(amount);
                                if (amount !== item.amount) onChange({ ...item, amount });
                            }}
                        />}
                        <div style={{ width: "70px", display: "flex", justifyContent: "center" }}>
                            <input type="checkbox" checked={item.buyAll} className="item-checkbox"
                                aria-label={item.name + ": " + t("Buy All")} style={{ accentColor: accent }}
                                onChange={() => onChange({ ...item, buyAll: !item.buyAll })}
                                title={t("Buy maximum amount (uses Set to Max button)")} />
                        </div>
                    </>}
                </div>
            ))}
        </div>
    );
}

export default function MerchantPage() {
    const t = useT();
    const { config, saveConfig, error, profileAccount } = useConfig();


    const [mariOpen, setMariOpen] = useState(false);
    const [jesterOpen, setJesterOpen] = useState(false);
    const [jesterExchangeOpen, setJesterExchangeOpen] = useState(false);
    const [rinOpen, setRinOpen] = useState(false);



    if (error) return <div style={{ padding: "20px", color: "red" }}>Error: {error}</div>;
    if (!config) return <div style={{ padding: "20px" }}>Loading...</div>;

    const canShop = !!(config.merchant_teleporter ||
        (config.fishing_mode && config.fishing_use_merchant_every_x_fish));
    const canNotify = canShop || !!(config.merchant_ocr ||
        (config.fishing_mode && config.fishing_use_merchant_ocr_every_x_fish));

    const updateConfig = (key: string, value: unknown) => {
        void saveConfig({ ...config, [key]: value }).catch(() => undefined);
    };
    const updateItem = (key: string) => (item: MerchantItem) => {
        const previous = config[key]?.[item.name];
        const fields = Array.isArray(previous) ? [...previous] : [false, 1, false, false];
        fields[0] = item.enabled;
        fields[1] = item.amount;
        if (fields.length < 3) fields[2] = false;
        fields[3] = item.buyAll;
        updateConfig(key, { ...config[key], [item.name]: fields });
    };
    const exchangeDefaults = ["Icicle", "Wind Essence", "Rainy Bottle", "Stella's Star", "Hour Glass",
        "Eternal Flame", "Piece of Star", "Feather Vial", "Curruptaine", "NULL"];
    const rinDefaults = ["Sunstone Talisman", "Moonstone Talisman", "Day and Night Talisman",
        "Overtime Talisman", "Soul Collector's Talisman", "Soul Master's Talisman"];

    const handleMerchantTeleporterToggle = (enabled: boolean) => {
        if (enabled && config.merchant_ocr) {
            alert("Please disable 'Detect merchant on chat (using OCR)' before enabling the Auto Merchant using Merchant Teleporter.");
            return;
        }
        updateConfig("merchant_teleporter", enabled);
    };

    const handleMerchantOcrToggle = (enabled: boolean) => {
        if (enabled && config.merchant_teleporter) {
            alert("Please disable 'Enable Auto Merchant (requires merchant teleporter)' before enabling merchant OCR detection.");
            return;
        }
        updateConfig("merchant_ocr", enabled);
    };

    return (
        <>
            <div className="page-header">
                <h2>Merchant</h2>
                <p>Configure merchant detection and auto-purchase settings</p>
            </div>

            {/* Merchant Settings */}
            <div className="card">
                <div className="card-header">
                    <div className="card-icon">🏪</div>
                    <div>
                        <h3>Merchant Teleporter</h3>
                        <p>Auto-use merchant teleporter to find merchants</p>
                    </div>
                </div>

                <ToggleSwitch
                    label="Enable Auto Merchant (requires merchant teleporter)"
                    description="Use merchant teleporter item periodically"
                    checked={config.merchant_teleporter || false}
                    onChange={handleMerchantTeleporterToggle}
                />
                {config.merchant_teleporter && (
                    <div className="duration-input" style={{ marginTop: "6px", marginBottom: "10px" }}>
                        <label className="form-label">Usage Duration:</label>
                        <input
                            className="form-input"
                            value={config.mt_duration || "1"}
                            onChange={(e) => updateConfig("mt_duration", e.target.value)}
                        />
                        <span className="unit">min</span>
                    </div>
                )}

                <ToggleSwitch
                    label="Detect merchant on chat (using OCR)"
                    description="Periodically check the Roblox chat for merchant spawn messages"
                    checked={config.merchant_ocr || false}
                    onChange={handleMerchantOcrToggle}
                />
                {config.merchant_ocr && (
                    <div className="info-banner" style={{ marginTop: "10px", marginBottom: "10px" }}>
                        {!profileAccount && !isLinuxDesktop && <ToggleSwitch
                            id="merchant-cache-hint"
                            label="Use Roblox cache hints"
                            description="Check chat sooner when the local cache shows fresh merchant activity. The cache is never changed, and chat still has to confirm each arrival."
                            checked={config.merchant_cache_hint === true}
                            onChange={enabled => updateConfig("merchant_cache_hint", enabled)}
                        />}
                        <strong>Reminder:</strong> This only detects the merchant and pings you if found on Roblox chat, so you have to interact with the merchant yourself.
                        <div className="form-row" style={{ marginTop: "10px" }}>
                            <div className="form-group">
                                <label className="form-label">Check interval (in secs)</label>
                                <input
                                    className="form-input"
                                    type="number"
                                    value={config.merchant_ocr_interval ?? "60"}
                                    min="1"
                                    onChange={(e) => updateConfig("merchant_ocr_interval", e.target.value)}
                                    style={{ width: "90px" }}
                                />
                            </div>
                        </div>
                    </div>
                )}

                {config.merchant_teleporter && <ToggleSwitch
                    label={t("Auto Merchant in Limbo")}
                    description={t("Use a Portable Crack to enter Limbo after a Merchant Teleporter visit outside Fishing Mode.")}
                    checked={config.auto_merchant_in_limbo || false}
                    onChange={(val) => updateConfig("auto_merchant_in_limbo", val)}
                />}

                {canShop && (
                <div className="form-row" style={{ marginTop: "10px" }}>
                    <div className="form-group">
                        <label className="form-label">Merchant item extra slot</label>
                        <p className="form-hint">Extra slot if your mouse missed / cannot reach merchant's 5th slot</p>
                        <input
                            className="form-input"
                            type="number" min={0} step={1} key={config.merchant_extra_slot}
                            defaultValue={config.merchant_extra_slot ?? "0"}
                            onBlur={e => {
                                const amount = Math.max(0, Math.floor(e.currentTarget.valueAsNumber || 0));
                                e.currentTarget.value = String(amount);
                                updateConfig("merchant_extra_slot", String(amount));
                            }}
                            style={{ width: "70px" }}
                        />
                    </div>
                </div>
                )}
            </div>

            {!canShop && <p className="form-hint">
                {t("Turn on Auto Merchant here or in Fishing to change purchases and Jester exchanges. Chat detection only sends alerts.")}
            </p>}
            {canShop && (
            <div className="card">
                <div className="card-header">
                    <div className="card-icon">💱</div>
                    <div>
                        <h3>Jester Exchange Settings</h3>
                        <p>Configure auto-exchange logic after a certain amount of Jester autobuy</p>
                    </div>
                </div>

                <ToggleSwitch
                    label="Enable Jester Auto Exchange"
                    checked={config.enable_jester_exchange || false}
                    onChange={(val) => updateConfig("enable_jester_exchange", val)}
                />
                
                {config.enable_jester_exchange && (
                    <div className="form-row" style={{ marginTop: "10px", marginBottom: "10px" }}>
                        <div className="form-group">
                            <label className="form-label">Exchange every X jester spawns</label>
                            <input
                                className="form-input"
                                type="number"
                                value={config.jester_exchange_threshold ?? "1"}
                                min="1"
                                onChange={(e) => updateConfig("jester_exchange_threshold", e.target.value)}
                                style={{ width: "90px" }}
                            />
                        </div>
                    </div>
                )}
                
                {config.enable_jester_exchange && (
                    <div style={{ marginTop: "15px" }}>
                        <div
                            className="card-header"
                            onClick={() => setJesterExchangeOpen(!jesterExchangeOpen)}
                            style={{ cursor: "pointer", userSelect: "none", padding: "10px", background: "rgba(0,0,0,0.1)", borderRadius: "6px" }}
                            title="Click to toggle"
                        >
                            <div style={{ flexGrow: 1 }}>
                                <h4>Select Items to Exchange</h4>
                            </div>
                            <div style={{ fontSize: "1.2rem", color: "var(--text-secondary)", transform: jesterExchangeOpen ? "rotate(180deg)" : "rotate(0deg)", transition: "transform 0.2s" }}>
                                ▼
                            </div>
                        </div>
                        {jesterExchangeOpen && <ItemTable items={parseItems(config.Jester_Exchange_Items, exchangeDefaults)} onChange={updateItem("Jester_Exchange_Items")} accent="#10b981" />}
                    </div>
                )}
            </div>)}

            {canNotify && (
            <div className="card">
                <div className="card-header">
                    <div className="card-icon">🔔</div>
                    <div>
                        <h3>Discord Pings</h3>
                        <p>{profileAccount ? t("Ping recipients come from the main panel.") : "Get notified when merchants are found"}</p>
                    </div>
                </div>

                <ToggleSwitch
                    label="Ping if Mari found?"
                    description={t("Discord IDs, comma-separated")}
                    checked={config.ping_mari || false}
                    onChange={(val) => updateConfig("ping_mari", val)}
                />
                {!profileAccount && config.ping_mari && (
                    <div className="form-group" style={{ marginTop: "6px", marginBottom: "10px" }}>
                        <label className="form-label">{t("Discord ping IDs")}</label>
                        <input
                            className="form-input"
                            value={config.mari_user_id || ""}
                            onChange={(e) => updateConfig("mari_user_id", e.target.value)}
                            placeholder={t("User ID, &Role ID")}
                            title={t("Separate IDs with commas. Use & before a role ID, or paste a Discord mention.")}
                            style={{ width: "240px" }}
                        />
                    </div>
                )}

                <ToggleSwitch
                    label="Ping if Jester found?"
                    description={t("Discord IDs, comma-separated")}
                    checked={config.ping_jester || false}
                    onChange={(val) => updateConfig("ping_jester", val)}
                />
                {!profileAccount && config.ping_jester && (
                    <div className="form-group" style={{ marginTop: "6px", marginBottom: "10px" }}>
                        <label className="form-label">{t("Discord ping IDs")}</label>
                        <input
                            className="form-input"
                            value={config.jester_user_id || ""}
                            onChange={(e) => updateConfig("jester_user_id", e.target.value)}
                            placeholder={t("User ID, &Role ID")}
                            title={t("Separate IDs with commas. Use & before a role ID, or paste a Discord mention.")}
                            style={{ width: "240px" }}
                        />
                    </div>
                )}

                <ToggleSwitch
                    label="Ping if Rin found?"
                    description={t("Discord IDs, comma-separated")}
                    checked={config.ping_rin || false}
                    onChange={(val) => updateConfig("ping_rin", val)}
                />
                {!profileAccount && config.ping_rin && (
                    <div className="form-group" style={{ marginTop: "6px", marginBottom: "10px" }}>
                        <label className="form-label">{t("Discord ping IDs")}</label>
                        <input
                            className="form-input"
                            value={config.rin_user_id || ""}
                            onChange={(e) => updateConfig("rin_user_id", e.target.value)}
                            placeholder={t("User ID, &Role ID")}
                            title={t("Separate IDs with commas. Use & before a role ID, or paste a Discord mention.")}
                            style={{ width: "240px" }}
                        />
                    </div>
                )}
            </div>)}

            {canShop && <>
            <div className="card">
                <div
                    className="card-header"
                    onClick={() => setMariOpen(!mariOpen)}
                    style={{ cursor: "pointer", userSelect: "none" }}
                    title="Click to toggle"
                >
                    <div className="card-icon">🎒</div>
                    <div style={{ flexGrow: 1 }}>
                        <h3>Mari Item Settings</h3>
                        <p>Select items to auto-purchase from Mari</p>
                    </div>
                    <div style={{ fontSize: "1.2rem", color: "var(--text-secondary)", transform: mariOpen ? "rotate(180deg)" : "rotate(0deg)", transition: "transform 0.2s" }}>
                        ▼
                    </div>
                </div>
                {mariOpen && <ItemTable items={parseItems(config.Mari_Items)} onChange={updateItem("Mari_Items")} accent="#7c5bf5" />}
            </div>

            {/* Jester stuffs */}
            <div className="card">
                <div
                    className="card-header"
                    onClick={() => setJesterOpen(!jesterOpen)}
                    style={{ cursor: "pointer", userSelect: "none" }}
                    title="Click to toggle"
                >
                    <div className="card-icon">🃏</div>
                    <div style={{ flexGrow: 1 }}>
                        <h3>Jester Item Settings</h3>
                        <p>Select items to auto-purchase from Jester</p>
                    </div>
                    <div style={{ fontSize: "1.2rem", color: "var(--text-secondary)", transform: jesterOpen ? "rotate(180deg)" : "rotate(0deg)", transition: "transform 0.2s" }}>
                        ▼
                    </div>
                </div>
                {jesterOpen && <ItemTable items={parseItems(config.Jester_Items)} onChange={updateItem("Jester_Items")} accent="#f59e0b" />}
            </div>

            {/* Rin stuff*/}
            <div className="card">
                <div
                    className="card-header"
                    onClick={() => setRinOpen(!rinOpen)}
                    style={{ cursor: "pointer", userSelect: "none" }}
                    title="Click to toggle"
                >
                    <div className="card-icon">🦊</div>
                    <div style={{ flexGrow: 1 }}>
                        <h3>Rin Item Settings</h3>
                        <p>Select items to auto-purchase from Rin</p>
                    </div>
                    <div style={{ fontSize: "1.2rem", color: "var(--text-secondary)", transform: rinOpen ? "rotate(180deg)" : "rotate(0deg)", transition: "transform 0.2s" }}>
                        ▼
                    </div>
                </div>
                {rinOpen && <ItemTable items={parseItems(config.Rin_Items, rinDefaults)} onChange={updateItem("Rin_Items")} accent="#06b6d4" />}
            </div>
            </>}
        </>
    );
}
