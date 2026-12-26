import { useConfig } from "../contexts/ConfigContext";
import AuraNameInput from "../components/AuraNameInput";
import ToggleSwitch from "../components/ToggleSwitch";
import { useT } from "../i18n";

const fields = {
    display: "grid", gap: 12, marginTop: 12,
    gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 185px), 1fr))",
};
const hint = { color: "var(--text-secondary)", fontSize: 12, lineHeight: 1.5 };
const limits = ["0", "100000", "1000000", "10000000", "100000000", "1000000000", "10000000000"];

export default function AurasPage() {
    const { config, saveConfig, error, profileAccount } = useConfig();
    const t = useT();
    if (error) return <div role="alert" style={{ padding: 20 }}>{error}</div>;
    if (!config) return <div style={{ padding: 20 }}>{t("Loading...")}</div>;

    const update = (key: string, value: string | boolean) => {
        void saveConfig({ ...config, [key]: value }).catch(() => {});
    };
    const auraList = (key: string, title: string, note: string) => (
        <div className="form-group" style={{ marginTop: 14 }}>
            <label htmlFor={key} className="form-label">{t(title)}</label>
            <AuraNameInput id={key} csv className="form-input" value={config[key] ?? ""}
                onValueChange={value => update(key, value)} placeholder={t("Aura names, separated by commas")}
                aria-describedby={key + "-note"} style={{ width: "100%" }} />
            <small id={key + "-note"} style={hint}>{t(note)}</small>
        </div>
    );
    const rarity = (key: string, title: string, fallback: string) => (
        <div className="form-group">
            <label htmlFor={key} className="form-label">{t(title)}</label>
            <input id={key} inputMode="numeric" className="form-input" style={{ width: "100%" }}
                value={config[key] ?? fallback} placeholder={fallback}
                onChange={event => {
                    const value = event.target.value.replace(/[,\s]/g, "");
                    if (/^[0-9]{0,20}$/.test(value)) update(key, value);
                }}
                onBlur={event => { if (!event.target.value) update(key, fallback); }} />
        </div>
    );
    const minimum = String(config.aura_webhook_minimum_rarity ?? "0");

    return <>
        <div className="page-header">
            <h2>{t("Auras")}</h2>
            <p>{t(profileAccount ? "Choose which aura rolls this account reports." : "Choose what reaches Discord and what to save as a clip.")}</p>
        </div>
        <div className="card">
            <ToggleSwitch label={t("Enable Aura Detection")}
                description={t("Send aura rolls to your enabled Discord webhooks.")}
                checked={!!config.enable_aura_detection} onChange={value => update("enable_aura_detection", value)} />
            {config.enable_aura_detection && <>
                <div style={fields}>
                    <div className="form-group">
                        <label className="form-label" htmlFor="aura-limit">{t("Minimum Rarity for Webhook")}</label>
                        <select id="aura-limit" className="form-input" style={{ width: "100%" }} value={minimum}
                            onChange={event => update("aura_webhook_minimum_rarity", event.target.value)}>
                            {[...new Set([...limits, minimum])].map(value =>
                                <option key={value} value={value}>{value === "0" ? t("Any rolling aura")
                                    : t("1 in") + " " + Number(value).toLocaleString("en-US") + "+"}</option>)}
                        </select>
                    </div>
                    {rarity("ping_minimum", "Ping Minimum Rarity", "100000")}
                    {!profileAccount && <div className="form-group">
                        <label htmlFor="aura-recipients" className="form-label">{t("Discord ping IDs")}</label>
                        <input id="aura-recipients" className="form-input" value={config.aura_user_id ?? ""}
                            placeholder={t("User ID, &Role ID")} style={{ width: "100%" }}
                            onChange={event => update("aura_user_id", event.target.value)} />
                    </div>}
                </div>
                {!profileAccount && <small style={hint}>{t("Separate IDs with commas. Use & before a role ID, or paste a Discord mention.")}</small>}
                {auraList("force_ping_auras", "Force Ping Auras", "Ping the selected recipients even below the rarity limits.")}
                {auraList("no_ping_auras", "Never ping", "Keep the usual webhook message without a mention. This overrides Force Ping.")}
                {auraList("no_report_auras", "Never report", "Skip the message, screenshot and ping. Local clips still work.")}
                {!profileAccount && <ToggleSwitch label={t("Aura Detection Screenshot")}
                    description={t("Attach a screenshot only when Roblox is focused and Fishing Mode is off.")}
                    checked={!!config.aura_detection_screenshot} onChange={value => update("aura_detection_screenshot", value)} />}
            </>}
        </div>
        {!profileAccount && <div className="card">
            <ToggleSwitch label={t("Enable Aura Recording")}
                description={t("Press your recorder shortcut 30 seconds after the roll, even when Discord alerts are off.")}
                checked={!!config.enable_aura_record} onChange={value => update("enable_aura_record", value)} />
            {config.enable_aura_record && <>
                <div style={fields}>
                    <div className="form-group">
                        <label className="form-label" htmlFor="aura-keybind">{t("Record Keybind")}</label>
                        <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                            <input id="aura-keybind" className="form-input" style={{ flex: "1 0 96px", minWidth: 0 }}
                                value={config.aura_record_keybind ?? "shift + F8"}
                                onChange={event => update("aura_record_keybind", event.target.value)} />
                            <button className="btn btn-accent" disabled={!String(config.aura_record_keybind ?? "shift + F8").trim()}
                                onClick={() => void window.pywebview?.api.test_aura_keybind?.()}>{t("Test Keybind")}</button>
                        </div>
                        <small style={hint}>{t("The test runs after 2 seconds.")}</small>
                    </div>
                    {rarity("aura_record_minimum", "Min Rarity to Record", "200000")}
                </div>
                {auraList("force_record_auras", "Force Record Auras", "Save a clip for these auras at any rarity.")}
            </>}
        </div>}
    </>;
}
