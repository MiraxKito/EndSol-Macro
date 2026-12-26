import { useEffect, useState } from "react";
import { useT } from "../i18n";
import { useConfig } from "../contexts/ConfigContext";
import ToggleSwitch from "../components/ToggleSwitch";
import { looksLikeWebhookUrl, getWebhookWarning } from "../utils/webhookGuard";
import { isLinuxDesktop } from "../utils/desktop";

/** same list as REMOTE_TOGGLE_FEATURES in mixin_remote.py */
const TOGGLE_FEATURES: [string, string][] = [
    ["fishing", "Fishing mode"],
    ["idle", "Idle mode"],
    ["potion", "Potion crafting"],
    ["reconnect", "Auto reconnect"],
    ["scheduled_rejoin", "Scheduled rejoin"],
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
    ["quest_board", "Quest Board"],
    ["memory_match", "Memory Match"],
    ["daily_checkin", "Daily Check-In"],
    ["jake", "Auto Jake Craft"],
    ["low_graphics", "Minimum Roblox graphics on reconnect"],
    ["merchant_teleporter", "Auto Merchant Teleporter"],
    ["merchant_chat", "Detect merchant on chat (using OCR)"],
    ["jester_exchange", "Enable Jester Auto Exchange"],
    ["fish_sell", "Enable fish selling"],
    ["fish_teleporter", "Merchant Teleporter · buy selected items"],
    ["fish_merchant_chat", "Roblox chat · notify only"],
    ["fish_br_sc", "Use BR/SC between catches"],
    ["eden", "Eden detection using OCR (detect on roblox chat)"],
    ["eden_contract", "Auto Eden's contract"],
    ["daily_claim", "Auto claim daily quests"],
    ["scheduled_app_restart", "Scheduled App Restart"],
];

type BotStatus = { running: boolean; connecting?: boolean; servers?: number; status?: string };
type Credentials = { token: string; owner: string };

export default function RemoteAccessPage({ active = true }: { active?: boolean }) {
    const { config, saveConfig, error } = useConfig();
    const t = useT();
    const [showHelp, setShowHelp] = useState(false);
    const [draft, setDraft] = useState<Credentials | null>(null);
    const [busy, setBusy] = useState(false);
    const [status, setStatus] = useState<BotStatus | null>(null);
    const [message, setMessage] = useState("");
    const remoteEnabled = !!config?.remote_access_enabled;

    useEffect(() => {
        if (!active || !remoteEnabled || busy) return;
        let alive = true;
        let timer: number | undefined;
        const poll = async () => {
            try {
                const state = await window.pywebview?.api.get_remote_bot_status?.();
                if (alive) setStatus(state ?? null);
            } catch {
                if (alive) setStatus(null);
            } finally {
                if (alive) timer = window.setTimeout(poll, 5000);
            }
        };
        void poll();
        return () => { alive = false; window.clearTimeout(timer); };
    }, [active, remoteEnabled, busy]);

    if (error) return <div role="alert" style={{ padding: 20 }}>{error}</div>;
    if (!config) return <div style={{ padding: 20 }}>{t("Loading...")}</div>;

    const saved = {
        token: String(config.remote_bot_token ?? "").trim(),
        owner: String(config.remote_allowed_user_id ?? "").trim(),
    };
    const credentials = draft ?? saved;
    const valid = (value: Credentials) => /^[1-9][0-9]{0,19}$/.test(value.owner)
        && !!value.token && !/\s|:\/\//.test(value.token);
    const edit = (field: keyof Credentials, value: string) => {
        if (looksLikeWebhookUrl(value)) {
            setMessage(getWebhookWarning(value, field === "owner" ? "Allowed User ID" : "Discord Bot Token") ?? "");
            return;
        }
        setMessage("");
        setDraft({ ...credentials, [field]: value.trim() });
    };
    const enable = async (enabled: boolean) => {
        if (busy) return;
        setBusy(true);
        setStatus(null);
        setMessage("");
        setDraft(null);
        try {
            await saveConfig({ ...config, remote_access_enabled: enabled });
            if (!enabled || valid(saved)) {
                const result = await window.pywebview?.api.set_remote_access?.(enabled);
                if (!result?.success) setMessage(t(result?.reason || "Could not change remote access."));
            }
        } catch {
            setMessage(t("Could not change remote access."));
        } finally {
            setBusy(false);
        }
    };
    const connect = async () => {
        if (busy || !valid(credentials)) return;
        setBusy(true);
        setStatus(null);
        setMessage("");
        try {
            if (draft) {
                await saveConfig({ ...config, remote_bot_token: draft.token, remote_allowed_user_id: draft.owner });
                setDraft(null);
            }
            const result = await window.pywebview?.api.restart_remote_bot?.();
            if (!result?.success) setMessage(t(String(result?.reason || "Restart failed")));
        } catch {
            setMessage(t("Restart failed"));
        } finally {
            setBusy(false);
        }
    };
    const state = busy || status?.connecting ? t("Connecting…")
        : status?.running ? t("Bot status: online")
        : status ? t("Bot status: offline") : t("Bot status: unknown");
    const notes: Record<string, string> = {
        login_error: "Login failed. Check your bot token.",
        shared: "This bot has other commands. Use a separate Discord application for EndSol.",
        no_guild: "Invite your bot to a server with the bot and applications.commands scopes.",
        sync_error: "Could not register commands. Check your invite permissions and restart the bot.",
        syncing: "Registering commands…",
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
                    description={t("Only your Discord user ID can control this macro. Replies are private.")}
                    checked={remoteEnabled}
                    disabled={busy}
                    onChange={enable}
                />
                {remoteEnabled && <div style={{ marginTop: 12, display: "grid", gap: 12 }}>
                    <div className="form-group">
                        <label htmlFor="remote-token" className="form-label">{t("Discord Bot Token:")}</label>
                        <input id="remote-token" type="password" autoComplete="new-password" spellCheck={false}
                            className="form-input" disabled={busy} value={credentials.token}
                            onChange={event => edit("token", event.target.value)}
                            placeholder={t("Enter your Discord bot token")} style={{ width: "100%", maxWidth: 440 }} />
                    </div>
                    <div className="form-group">
                        <label htmlFor="remote-owner" className="form-label">{t("Allowed User ID:")}</label>
                        <input id="remote-owner" inputMode="numeric" autoComplete="off" className="form-input"
                            disabled={busy} value={credentials.owner} onChange={event => edit("owner", event.target.value)}
                            placeholder="123456789012345678" style={{ width: "100%", maxWidth: 240 }} />
                        <small style={{ color: "var(--text-secondary)" }}>{t(!valid(credentials)
                            ? "Enter a bot token and your Discord user ID first."
                            : draft ? "Changes take effect only after you save and connect."
                            : "Use your own user ID, not a role or server ID.")}</small>
                    </div>
                    <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 12 }}>
                        <button className="btn btn-accent" disabled={busy || !valid(credentials)} onClick={connect}>
                            {t(draft ? "Save and connect" : status?.running ? "Restart bot" : "Connect bot")}
                        </button>
                        {draft && <button className="btn btn-secondary" disabled={busy}
                            onClick={() => { setDraft(null); setMessage(""); }}>{t("Cancel")}</button>}
                        <span role="status" style={{ color: status?.running ? "var(--accent-text)" : "var(--text-secondary)" }}>
                            {state}{!!status?.running && !!status.servers && <> · {t("Servers:")} {status.servers}</>}
                        </span>
                    </div>
                    {status?.status && notes[status.status] &&
                        <small style={{ color: "var(--text-secondary)" }}>{t(notes[status.status])}</small>}
                </div>}
                {message && <div role="alert" className="info-banner">{message}</div>}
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
                            <li>{t("Use a separate application. Turn on Remote Access, enter the token and owner ID, then select Save and connect.")}</li>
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
                                    ["/screenshot [target]", "Send the game, Inventory, Aura Storage or Daily Quests to your webhooks"],
                                    ["/screenshot_all", "Capture all Roblox windows in Multiple-Instances mode"],
                                    ["/reroll_quest", "Reroll a daily quest"],
                                    ["/rejoin", "Request a server rejoin through Auto Reconnect"],
                                    ["/shutdown_pc [cancel]", "Shut down this Windows PC after 20 seconds, or cancel the request"],
                                    ["/toggle <feature> [on|off]", "Turn a feature on or off (fishing, idle, potion, aura, ...)"],
                                    ["/set [setting] [value]", "Run /set to see supported settings, current values and limits."],
                                    ["/logs [lines]", "Send the last 30 log lines by default"],
                                    ["/biome", "Current biome, last aura and biome counts"],
                                    ["/stats", "Today's macro stats"],
                                    ["/restart_macro", "Stop and start the macro again"],
                                    ["/restart_app [confirm]", "Close and reopen EndSol itself after stopping the cycle"],
                                    ["/close_roblox_and_stop_macro", "Close Roblox and stop the macro"],
                                    ["/help", "This list in Discord"],
                                ].filter(([cmd]) => !isLinuxDesktop || (cmd !== "/screenshot_all" && !cmd.startsWith("/shutdown_pc") && !cmd.startsWith("/restart_app"))).map(([cmd, desc]) => (
                                    <tr key={cmd}>
                                        <td style={{ padding: "3px 8px 3px 0", whiteSpace: "nowrap", color: "#7db4ff", fontFamily: "monospace" }}>{cmd}</td>
                                        <td style={{ padding: "3px 0", color: "var(--text-muted, #aaa)" }}>{t(desc)}</td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>

                        <p style={{ color: "var(--text-muted, #999)", fontSize: 12, marginTop: 12 }}>
                            {t("Only your Discord user ID can send commands. While fishing, actions wait for a catch or sale to finish. A full screenshot keeps you at the fishing spot.")}
                        </p>
                        {!isLinuxDesktop && <p className="form-hint">
                            {t("While the cycle is stopped on Windows, you can take screenshots, equip an aura or use an item. Inventory actions still require Roblox to be in the game and your points to be calibrated.")}
                        </p>}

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
