import { useEffect, useState } from "react";
import { useT } from "../i18n";
import { useConfig } from "../contexts/ConfigContext";
import ToggleSwitch from "../components/ToggleSwitch";
import { looksLikeWebhookUrl, getWebhookWarning } from "../utils/webhookGuard";

/** same list as REMOTE_TOGGLE_FEATURES in mixin_remote.py */
const TOGGLE_FEATURES: [string, string][] = [
    ["fishing", "Fishing mode"],
    ["idle", "Idle mode"],
    ["potion", "Potion crafting"],
    ["reconnect", "Auto reconnect"],
    ["aura", "Aura detection"],
    ["record", "Aura recording"],
    ["obby", "Obby path"],
        ["autopop_glitched", "Auto-pop in Glitched"],
    ["autopop_cyberspace", "Auto-pop in Cyberspace"],
    ["autopop_dreamspace", "Auto-pop in Dreamspace"],
    ["buff_glitched", "Luck buffs in Glitched"],
    ["roll", "Auto-roll"],
    ["failsafe", "OCR failsafe"],
    ["idle_start", "Auto start after idle"],
    ["fishing_rejoin", "Fishing failsafe rejoin"],
    ["nonvip", "Non-VIP walk speed"],
];

export default function RemoteAccessPage() {
    const { config, saveConfig, error } = useConfig();
    const t = useT();
    const [showHelp, setShowHelp] = useState(false);
    const remoteEnabled = !!config?.remote_access_enabled;
    const [botRunning, setBotRunning] = useState<boolean | null>(null);
    const [botMsg, setBotMsg] = useState("");

    // Live bot status: the bot used to die silently on transient network
    // errors, so the panel now shows whether the gateway is actually online.
    useEffect(() => {
        if (!remoteEnabled) { setBotRunning(null); return; }
        let alive = true;
        const poll = () => {
            window.pywebview?.api?.get_remote_bot_status?.().then((s: any) => {
                if (alive && s) setBotRunning(!!s.running);
            }).catch(() => {});
        };
        poll();
        const id = setInterval(poll, 5000);
        return () => { alive = false; clearInterval(id); };
    }, [remoteEnabled]);

    const handleRestartBot = async () => {
        setBotMsg(t("Restarting the bot…"));
        try {
            const res = await window.pywebview?.api?.restart_remote_bot?.();
            setBotMsg(res?.success
                ? (res.running ? t("Bot restarted — connecting to Discord…") : t("Bot thread did not survive startup — check the logs"))
                : (res?.reason || t("Restart failed")));
        } catch (e) {
            setBotMsg(t("Restart failed"));
        }
    };

    if (error) return <div style={{ padding: "20px", color: "red" }}>Error: {error}</div>;
    if (!config) return <div style={{ padding: "20px" }}>Loading...</div>;

    const updateConfig = (key: string, value: any) => {
        saveConfig({ ...config, [key]: value });
    };

    const handleBotTokenChange = (val: string) => {
        if (looksLikeWebhookUrl(val)) {
            alert(getWebhookWarning(val, "Discord Bot Token"));
            return;
        }
        updateConfig("remote_bot_token", val);
    };

    const handleUserIdChange = (val: string) => {
        if (looksLikeWebhookUrl(val)) {
            alert(getWebhookWarning(val, "Allowed User ID"));
            return;
        }
        updateConfig("remote_allowed_user_id", val);
    };

    return (
        <>
            <div className="page-header" style={{ display: "flex", alignItems: "center", gap: 12 }}>
                <div style={{ flex: 1 }}>
                    <h2>{t("Remote Access")}</h2>
                    <p>{t("Control your macro remotely via a Discord bot")}</p>
                </div>
                <button
                    className="btn btn-secondary"
                    title="How to set up the Discord bot and its commands"
                    onClick={() => setShowHelp(true)}
                >
                    ?
                </button>
            </div>

            <div className="card">
                <div className="card-header">
                    <div className="card-icon">🔑</div>
                    <div>
                        <h3>Remote Access Control</h3>
                        <p>Enable and configure remote macro control</p>
                    </div>
                </div>

                <ToggleSwitch
                    label={t("Enable Remote Access Control")}
                    description={t("Turns the Discord bot online/offline immediately (bot must be started with the macro running).")}
                    checked={config.remote_access_enabled || false}
                    onChange={async (val) => {
                        updateConfig("remote_access_enabled", val);
                        try {
                            await window.pywebview?.api?.set_remote_access?.(val);
                        } catch (e) {
                            console.error("set_remote_access failed:", e);
                        }
                    }}
                />

                {config.remote_access_enabled && (
                    <div style={{ marginTop: "12px", display: "flex", flexDirection: "column", gap: "12px" }}>
                        <div className="form-group">
                            <label className="form-label">{t("Discord Bot Token:")}</label>
                            <input
                                className="form-input"
                                type="password"
                                value={config.remote_bot_token || ""}
                                onChange={(e) => handleBotTokenChange(e.target.value)}
                                placeholder={t("Enter your Discord bot token")}
                                style={{ width: "100%", maxWidth: "440px" }}
                            />
                        </div>

                        <div className="form-group">
                            <label className="form-label">{t("Allowed User ID:")}</label>
                            <input
                                className="form-input"
                                value={config.remote_allowed_user_id || ""}
                                onChange={(e) => handleUserIdChange(e.target.value)}
                                placeholder="123456789012345678"
                                style={{ width: "220px" }}
                            />
                        </div>

                        <div className="form-group" style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
                            <span style={{ fontSize: '0.9rem', color: botRunning === null ? 'var(--text-muted)' : botRunning ? '#4ade80' : '#f87171' }}>
                                {botRunning === null ? t("Bot status: unknown") : botRunning ? t("Bot status: online") : t("Bot status: offline")}
                            </span>
                            <button
                                className="btn"
                                onClick={handleRestartBot}
                                style={{ padding: '6px 14px', cursor: 'pointer' }}
                                title={t("Stops the bot and starts a fresh Discord session")}
                            >
                                {t("Restart bot")}
                            </button>
                            {botMsg && <span style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>{botMsg}</span>}
                        </div>

                        <div>
                            <a
                                href="https://www.youtube.com/watch?v=dZzQytUMlCE"
                                target="_blank"
                                rel="noreferrer"
                                style={{
                                    color: "royalblue",
                                    textDecoration: "underline",
                                    cursor: "pointer",
                                    fontSize: "13px",
                                }}
                            >
                                {t("Setup tutorial")}
                            </a>
                            <div style={{ fontSize: "11px", color: "var(--text-muted)", marginTop: "4px" }}>
                                {t("That video is the old Coteab Macro tutorial - it is not by the EndSol author and it does not show the current version of the macro.")}
                            </div>
                        </div>
                    </div>
                )}
            </div>

            {showHelp && (
                <div className="biome-confirm-overlay" onClick={() => setShowHelp(false)}>
                    <div
                        className="biome-confirm-modal"
                        style={{ borderRadius: 0, maxWidth: 560, textAlign: "left", maxHeight: "80vh", overflowY: "auto" }}
                        onClick={(e) => e.stopPropagation()}
                    >
                        <h3 style={{ marginTop: 0, color: "var(--text, #eee)" }}>{t("Remote Access — Help")}</h3>

                        <p style={{ fontWeight: 700, margin: "12px 0 6px" }}>{t("Setup")}</p>
                        <ol style={{ margin: 0, paddingLeft: 20, lineHeight: 1.7 }}>
                            <li>Open the <b>Discord Developer Portal</b> → New Application → tab <b>Bot</b> → copy the token and paste it into <b>Bot Token</b> below.</li>
                            <li>In Discord enable <b>Settings → Advanced → Developer Mode</b>, right-click your own name → <b>Copy User ID</b> → paste into <b>Allowed User ID</b> (only this user can send commands).</li>
                            <li>Invite the bot to your server: Developer Portal → <b>OAuth2 → URL Generator</b> → check scopes <b>bot</b> + <b>applications.commands</b> → open the generated URL.</li>
                            <li>Turn on <b>Enable Remote Access Control</b>. The bot comes online together with the macro.</li>
                        </ol>

                        <p style={{ fontWeight: 700, margin: "14px 0 6px" }}>{t("Commands (slash commands in Discord)")}</p>
                        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
                            <tbody>
                                {[
                                    ["/start", "Start the macro"],
                                    ["/stop", "Stop the macro"],
                                    ["/status", "Status, biome, session time, biome counts"],
                                    ["/use <item> [amount]", "Use an item remotely"],
                                    ["/equip_aura <name>", "Equip an aura by name"],
                                    ["/check_merchant", "Teleport to the merchant and check it"],
                                    ["/screenshot [target]", "Send a screenshot to your webhooks"],
                                    ["/screenshot_all", "Capture all Roblox windows in Multiple-Instances mode"],
                                    ["/reroll_quest", "Reroll a daily quest"],
                                    ["/rejoin", "Request a server rejoin through Auto Reconnect"],
                                    ["/toggle <feature> [on|off]", "Turn a feature on or off (fishing, idle, potion, aura, ...)"],
                                    ["/logs [lines]", "Send the last 30 log lines by default"],
                                    ["/biome", "Current biome, last aura and biome counts"],
                                    ["/stats", "Today's macro stats"],
                                    ["/restart_macro", "Stop and start the macro again"],
                                    ["/close_roblox_and_stop_macro", "Kill Roblox and stop the macro"],
                                    ["/help", "This list in Discord"],
                                ].map(([cmd, desc]) => (
                                    <tr key={cmd}>
                                        <td style={{ padding: "3px 8px 3px 0", whiteSpace: "nowrap", color: "#7db4ff", fontFamily: "monospace" }}>{cmd}</td>
                                        <td style={{ padding: "3px 0", color: "var(--text-muted, #aaa)" }}>{t(desc)}</td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>

                        <p style={{ color: "var(--text-muted, #999)", fontSize: 12, marginTop: 12 }}>
                            {t("Commands only work from the Allowed User ID. During fishing, actions wait until the catch result is closed or the sale finishes. Fullscreen screenshots keep you at the fishing spot.")}
                        </p>

                        <div style={{ marginTop: 14, padding: "12px 14px", background: "rgba(255,255,255,0.03)", borderRadius: 8, border: "1px solid rgba(255,255,255,0.07)" }}>
                            <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 8 }}>
                                {t("Features you can switch with /toggle")}
                            </div>
                            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(210px, 1fr))", gap: "4px 14px" }}>
                                {TOGGLE_FEATURES.map(([name, desc]) => (
                                    <div key={name} style={{ fontSize: 12, color: "var(--text-muted, #aaa)" }}>
                                        <code style={{ color: "#7db4ff" }}>/toggle {name}</code>
                                        <span> — {t(desc)}</span>
                                    </div>
                                ))}
                            </div>
                        </div>

                        <div style={{ textAlign: "center", marginTop: 14 }}>
                            <button className="btn btn-secondary" onClick={() => setShowHelp(false)}>{t("Close")}</button>
                        </div>
                    </div>
                </div>
            )}
        </>
    );
}
