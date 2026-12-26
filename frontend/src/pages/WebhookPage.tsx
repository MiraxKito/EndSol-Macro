import { useState, useRef, useEffect } from "react";
import { useConfig } from "../contexts/ConfigContext";
import { isTrackedBiome } from "../data/biomes";
import { isDiscordWebhookUrl, getWebhookWarning, looksLikeWebhookUrl, moveWebhookJoinRestriction, updateWebhookJoinRestriction } from "../utils/webhookGuard";
import { useT } from "../i18n";

const ROBLOX_USERNAME_RE = /^[A-Za-z0-9_]{3,20}$/;

function usernameFormatError(val: string): string {
    const raw = String(val || "").trim();
    if (!raw) return "A Roblox username is required — the macro cannot start without it.";
    if (!ROBLOX_USERNAME_RE.test(raw)) return "Invalid username (3–20 characters: letters, digits, underscore only).";
    return "";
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

const RARE_BIOMES = new Set(["GLITCHED", "DREAMSPACE", "CYBERSPACE"]);
const ADMIN_BIOMES = new Set(["THE HYPERSPACE REALM", "赤い満月", "THE NULL'S EXISTENCE", "THE CITADEL OF ORDERS"]);

type BiomePingEntry = { id: string; type?: string } | string;

function displayedMentions(entry?: BiomePingEntry) {
    if (typeof entry === "string") return entry;
    const value = String(entry?.id ?? "");
    // Old dropdowns treated every bare ID as a role. Keep explicit mentions intact.
    if (String(entry?.type).trim().toLowerCase() !== "roleid") return value;
    return value.replace(/(^|[,\s])(\d{1,20})(?=$|[,\s])/g, "$1&$2");
}

export default function WebhookPage({ active = true }: { active?: boolean } = {}) {
    const { config, saveConfig, error, biomeColors, biomeCatalog, waitForSaves, profileAccount } = useConfig();
    const t = useT();
    const [testing, setTesting] = useState(false);
    const [delivery, setDelivery] = useState("");
    const testId = useRef(0);
    const [urlDraft, setUrlDraft] = useState<{ rows: string[]; saved: string[] } | null>(null);
    const [visible, setVisible] = useState<Record<number, boolean>>({});
    const [usernameCheck, setUsernameCheck] = useState<{ state: "idle" | "checking" | "ok" | "warn" | "fail"; message: string }>({ state: "idle", message: "" });

    const currentUsername = String(config?.roblox_username || "").trim();
    const usernameFormatMsg = usernameFormatError(currentUsername);
    const checkId = useRef(0);
    useEffect(() => {
        checkId.current++;
        setUsernameCheck({ state: "idle", message: "" });
    }, [currentUsername]);
    useEffect(() => { if (!active) setVisible({}); }, [active]);
    const recipientKey = JSON.stringify([config?.webhook_url, config?.webhook_disabled_urls]);
    useEffect(() => {
        testId.current++;
        setDelivery("");
    }, [recipientKey]);
    useEffect(() => {
        const clear = () => { setVisible({}); setUrlDraft(null); setDelivery(""); testId.current++; };
        window.addEventListener("endsol:replace-profile", clear);
        return () => window.removeEventListener("endsol:replace-profile", clear);
    }, []);

    // Online existence check runs ONLY when the field loses focus (format
    // validation itself is instant and request-free). The backend adds a
    // 5-minute cache + a 2 s process-wide gap, so no typing session can
    // spam the Roblox users API.
    const checkUsernameOnline = async (raw: string) => {
        if (profileAccount) return;
        const id = ++checkId.current;
        if (!raw || usernameFormatError(raw)) {
            setUsernameCheck({ state: "idle", message: "" });
            return;
        }
        setUsernameCheck({ state: "checking", message: "Checking the username on Roblox…" });
        try {
            const res = await window.pywebview?.api?.validate_roblox_username?.(raw);
            if (id !== checkId.current) return;
            if (Array.isArray(res) && res[0] === true && res[1] === "ok") {
                setUsernameCheck({ state: "ok", message: "✓ Username confirmed on Roblox." });
            } else if (Array.isArray(res) && !res[0]) {
                setUsernameCheck({ state: "fail", message: String(res[2] || "Username not found on Roblox.") });
            } else {
                setUsernameCheck({ state: "warn", message: String(res?.[2] || "Could not verify online.") });
            }
        } catch {
            if (id === checkId.current) setUsernameCheck({ state: "warn", message: "Could not verify online." });
        }
    };

    if (error) return (
        <div style={{ padding: "20px", color: "#ef4444" }}>
            <h3>Error Loading Config</h3>
            <p>{error}</p>
        </div>
    );

    if (!config) return <div style={{ padding: "20px" }}>Loading config...</div>;

    const savedUrls = Array.isArray(config.webhook_url)
        ? config.webhook_url.filter(value => typeof value === "string")
        : [String(config.webhook_url || "")];
    // Empty rows belong to the editor. Only keep them against the same saved list.
    const urls = urlDraft && urlDraft.saved.length === savedUrls.length
        && urlDraft.saved.every((url, i) => url === savedUrls[i])
        ? urlDraft.rows : savedUrls.length ? savedUrls : [""];
    const restrictedUrls: string[] = Array.isArray(config.webhook_rare_join_only_urls) ? config.webhook_rare_join_only_urls : [];
    const disabledUrls: string[] = Array.isArray(config.webhook_disabled_urls) ? config.webhook_disabled_urls : [];
    const dedicatedUrl = String(config.multi_instance_webhook_url || "");
    const hasDestination = urls.some(url => isDiscordWebhookUrl(url) && !disabledUrls.includes(url.trim()));
    const biomes = config.biome_notifier || {};
    const biomePings: Record<string, BiomePingEntry> = config.biome_pings || {};

    // Build ordered biome list from biome_notifier keys (excluding NORMAL)
    const knownBiomeNames = [
        "WINDY", "RAINY", "SNOWY", "SAND STORM", "HELL", "STARFALL", "CORRUPTION", "NULL",
        "LOST FOREST",
        "AURORA", "HEAVEN", "EGGLAND", "BLAZING SUN", "INCINERATOR", "PUMPKIN MOON", "GRAVEYARD", "BLOOD RAIN",
        "GLITCHED", "DREAMSPACE", "CYBERSPACE", "SINGULARITY", "THE RADIANT FOREST",
        "THE HYPERSPACE REALM", "赤い満月",
        "THE NULL'S EXISTENCE", "THE CITADEL OF ORDERS"
    ];
    const allBiomeNames = Array.from(new Set([...knownBiomeNames, ...Object.keys(biomeCatalog)]))
        .filter(isTrackedBiome)
        .sort((a, b) => {
            const knownOrder = [
                "GLITCHED", "DREAMSPACE", "CYBERSPACE", "SINGULARITY", "THE RADIANT FOREST",
                "WINDY", "RAINY", "SNOWY", "SAND STORM",
                "HELL", "STARFALL", "CORRUPTION", "NULL", "LOST FOREST",
                "AURORA", "HEAVEN", "EGGLAND", "BLAZING SUN", "INCINERATOR",
                "PUMPKIN MOON", "GRAVEYARD", "BLOOD RAIN",
                "THE HYPERSPACE REALM", "\u8d64\u3044\u6e80\u6708",
                "THE NULL'S EXISTENCE", "THE CITADEL OF ORDERS"
            ];
            const ai = knownOrder.indexOf(a);
            const bi = knownOrder.indexOf(b);
            if (ai !== -1 && bi !== -1) return ai - bi;
            if (ai !== -1) return -1;
            if (bi !== -1) return 1;
            return a.localeCompare(b);
        });

    const concertNames = allBiomeNames.filter(b => biomeCatalog[b]?.category === "concert");
    const otherBiomeNames = allBiomeNames.filter(b => !RARE_BIOMES.has(b) && !concertNames.includes(b));

    function getBiomeColor(biome: string): string {
        return biomeColors[biome] || FALLBACK_BIOME_COLORS[biome] || "#9ca3af";
    }

    const updateUrls = (newUrls: string[], joinRestrictions = restrictedUrls, disabled = disabledUrls) => {
        const saved = [...new Set(newUrls.map(url => url.trim()).filter(Boolean))];
        const rows = newUrls.map(url => url.trim());
        setUrlDraft(rows.includes("") ? { rows, saved } : null);
        saveConfig({ ...config, webhook_url: saved, webhook_urls: saved,
            webhook_rare_join_only_urls: joinRestrictions, webhook_disabled_urls: disabled });
    };

    const addUrl = () => setUrlDraft({ rows: [...urls, ""], saved: savedUrls });
    const removeUrl = (i: number) => {
        setVisible({});
        const remaining = urls.filter((_: string, idx: number) => idx !== i);
        const other = [...remaining, dedicatedUrl];
        updateUrls(remaining, moveWebhookJoinRestriction(restrictedUrls, urls[i], "", other),
            moveWebhookJoinRestriction(disabledUrls, urls[i], "", other));
    };

    const updateUrl = (i: number, val: string) => {
        const next = [...urls];
        next[i] = val;
        const otherUrls = urls.filter((_: string, idx: number) => idx !== i);
        const other = [...otherUrls, dedicatedUrl];
        updateUrls(next, moveWebhookJoinRestriction(restrictedUrls, urls[i], val, other),
            moveWebhookJoinRestriction(disabledUrls, urls[i], val, other));
    };

    const toggleVisible = (i: number) => {
        setVisible(prev => ({ ...prev, [i]: !prev[i] }));
    };

    const updateBiomeSetting = (biome: string, value: string) => {
        const newNotifier = { ...biomes, [biome]: value };
        saveConfig({ ...config, biome_notifier: newNotifier });
    };

    const updateBiomePing = (biome: string, value: string) => {
        if (looksLikeWebhookUrl(value)) {
            alert(t("Paste Discord IDs here, not a webhook URL."));
            return;
        }
        const updated = { ...biomePings, [biome]: { id: value, type: "userid" } };
        void saveConfig({ ...config, biome_pings: updated }).catch(() => undefined);
    };

    const handleRobloxUsernameChange = (val: string) => {
        if (looksLikeWebhookUrl(val)) {
            alert(getWebhookWarning(val, "Roblox Username"));
            return;
        }
        saveConfig({ ...config, roblox_username: val });
    };

    const handlePrivateServerLinkChange = (val: string) => {
        if (looksLikeWebhookUrl(val)) {
            alert(getWebhookWarning(val, "Private Server Link"));
            return;
        }
        saveConfig({ ...config, private_server_link: val });
    };

    const handleTestWebhooks = async () => {
        if (testing || !hasDestination) return;
        const id = ++testId.current;
        setTesting(true);
        setDelivery("");
        try {
            if (!await waitForSaves() || id !== testId.current) return;
            const result = await window.pywebview?.api?.send_webhook_status("EndSol webhook test", 5814783);
            if (id !== testId.current) return;
            setDelivery(result?.total > 0
                ? t("Delivered") + ": " + result.sent + " / " + result.total
                : t("Could not confirm delivery. Check the log."));
        } catch {
            if (id === testId.current) setDelivery(t("Could not confirm delivery. Check the log."));
        } finally { setTesting(false); }
    };

    const renderBiomeRow = (biome: string) => {
        const names = displayedMentions(biomePings[biome]);
        const invalid = names.split(/[,\s]+/).some(token => token && !/^(?:&?\d{1,20}|<@[&!]?\d{1,20}>)$/.test(token));
        const isSpecial = ADMIN_BIOMES.has(biome);
        const defaultOn = ["rare", "admin"].includes(biomeCatalog[biome]?.category) ||
            ["SINGULARITY", "THE RADIANT FOREST"].includes(biome);
        const notify = String(biomes[biome] ?? (defaultOn ? "Message" : "None")).toLowerCase() !== "none";
        const color = getBiomeColor(biome);
        const name = biomeCatalog[biome]?.display_name || biome;

        return (
            <div
                key={biome}
                style={{
                    display: "grid",
                    gridTemplateColumns: "minmax(100px, 30%) minmax(0, 1fr)",
                    gap: "10px",
                    alignItems: "center",
                    padding: "10px 12px",
                    borderBottom: "1px solid var(--border-color)",
                }}
            >
                {/* Biome label + message dropdown */}
                <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
                    <span
                        style={{
                            width: "8px",
                            height: "8px",
                            borderRadius: "999px",
                            background: color,
                            flexShrink: 0,
                        }}
                    />
                    <span
                        style={{
                            fontWeight: 600,
                            fontSize: "13px",
                            color: "var(--text-primary)",
                            overflowWrap: "anywhere",
                        }}
                    >
                        {name}
                    </span>
                </div>

                {/* Controls row */}
                <div style={{ display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap" }}>
                    {!isSpecial && (
                        <select
                            className="form-input"
                            aria-label={name + ": " + t("Notifications")}
                            style={{ width: "125px", fontSize: "12px", padding: "5px 6px" }}
                            value={notify ? "Message" : "None"}
                            onChange={(e) => updateBiomeSetting(biome, e.target.value)}
                        >
                            <option value="Message">Message</option>
                            <option value="None">None</option>
                        </select>
                    )}

                    {!profileAccount && (isSpecial || notify) && <div style={{ flex: "1 1 155px", minWidth: 0 }}>
                        <input
                            className="form-input" aria-label={name + ": " + t("Discord ping IDs")}
                            aria-invalid={invalid} aria-describedby="biome-mention-hint"
                            placeholder={t("User ID, &Role ID")}
                            style={{ width: "100%", fontSize: "12px", padding: "6px 8px" }}
                            value={names}
                            onChange={e => updateBiomePing(biome, e.target.value)}
                        />
                        {invalid && <div className="form-hint" style={{ color: "var(--warning)" }}>
                            {t("Unrecognized IDs are skipped. Use digits for a user or & followed by digits for a role.")}
                        </div>}
                    </div>}
                </div>
            </div>
        );
    };

    return (
        <>
            {!profileAccount && <>
            <div className="page-header">
                <h2>Webhook</h2>
                <p>Configure Discord webhook URLs for notifications</p>
            </div>

            <div className="card">
                <div className="card-header">
                    <div className="card-icon">👤</div>
                    <div>
                        <h3>Your Roblox username</h3>
                        <p>{t("Use your account username, not your display name.")}</p>
                    </div>
                </div>
                <input
                    className="form-input"
                    id="roblox-username"
                    placeholder="Enter your Roblox username"
                    style={{ width: "100%", borderColor: usernameFormatMsg ? "#ef4444" : undefined }}
                    value={config.roblox_username || ""}
                    onChange={(e) => handleRobloxUsernameChange(e.target.value)}
                    onBlur={() => checkUsernameOnline(currentUsername)}
                />
                {usernameFormatMsg && (
                    <p style={{ color: "#ef4444", fontSize: "12.5px", margin: "6px 0 0" }}>
                        ⚠ {usernameFormatMsg} The macro refuses to start until this is fixed.
                    </p>
                )}
                {!usernameFormatMsg && usernameCheck.state === "checking" && (
                    <p style={{ color: "var(--text-muted, #94a3b8)", fontSize: "12.5px", margin: "6px 0 0" }}>⏳ {usernameCheck.message}</p>
                )}
                {!usernameFormatMsg && usernameCheck.state === "ok" && (
                    <p style={{ color: "#4ade80", fontSize: "12.5px", margin: "6px 0 0" }}>{usernameCheck.message}</p>
                )}
                {!usernameFormatMsg && usernameCheck.state === "warn" && (
                    <p style={{ color: "#fbbf24", fontSize: "12.5px", margin: "6px 0 0" }}>⚠ {usernameCheck.message}</p>
                )}
                {!usernameFormatMsg && usernameCheck.state === "fail" && (
                    <p style={{ color: "#ef4444", fontSize: "12.5px", margin: "6px 0 0" }}>⚠ {usernameCheck.message}</p>
                )}
                {!usernameFormatMsg && usernameCheck.state !== "fail" && (
                    <p style={{ color: "var(--text-muted, #94a3b8)", fontSize: "12px", margin: "6px 0 0" }}>
                        Statistics and log reading are attributed to this player on the <b>main window</b> only.
                    </p>
                )}
            </div>

            <div className="card">
                <div className="card-header">
                    <div className="card-icon">🔗</div>
                    <div>
                        <h3>Discord Webhook URLs</h3>
                        <p>Multiple webhook URLs are supported!</p>
                    </div>
                </div>

                <div className="webhook-list">
                    {urls.map((url: string, i: number) => (
                        <div key={i} className="webhook-entry">
                            <button
                                className="btn-icon"
                                onClick={() => toggleVisible(i)}
                                aria-label={t(visible[i] ? "Hide URL" : "Show URL") + " " + (i + 1)}
                                style={{
                                    marginRight: "8px",
                                    background: "rgba(255,255,255,0.1)",
                                    border: "none",
                                    borderRadius: "4px",
                                    width: "32px",
                                    height: "32px",
                                    cursor: "pointer",
                                    display: "flex",
                                    alignItems: "center",
                                    justifyContent: "center"
                                }}
                                title={visible[i] ? "Hide URL" : "Show URL"}
                            >
                                {visible[i] ? "👁️" : "🔒"}
                            </button>
                            <input
                                type={visible[i] ? "text" : "password"}
                                className="form-input"
                                placeholder={`Webhook URL ${i + 1}`}
                                autoComplete="off"
                                aria-invalid={Boolean(url.trim()) && !isDiscordWebhookUrl(url)}
                                value={url}
                                onChange={(e) => updateUrl(i, e.target.value)}
                            />
                            <button className="btn-remove" onClick={() => removeUrl(i)}>
                                ×
                            </button>
                            <div className="webhook-options">
                                {!!url.trim() && !isDiscordWebhookUrl(url) && <span role="alert" style={{ color: "var(--warning)", flexBasis: "100%" }}>
                                    {t("Not a Discord webhook URL. EndSol skips this address.")}
                                </span>}
                                {!!url.trim() && !disabledUrls.includes(url.trim()) && <label className="webhook-join-option">
                                    <input
                                        type="checkbox"
                                        aria-label={`${t("Join Server only for rare biomes")} (${t("Webhook URL")} ${i + 1})`}
                                        disabled={!url.trim()}
                                        checked={restrictedUrls.includes(url.trim())}
                                        onChange={(e) => updateUrls(urls, updateWebhookJoinRestriction(restrictedUrls, url, e.target.checked))}
                                    />
                                    {t("Join Server only for rare biomes")}
                                </label>}
                                {!!url.trim() && <label className="webhook-join-option">
                                    <input
                                        type="checkbox"
                                        aria-label={`${t("Enabled")} (${t("Webhook URL")} ${i + 1})`}
                                        disabled={!url.trim()}
                                        checked={!disabledUrls.includes(url.trim())}
                                        onChange={(e) => updateUrls(urls, restrictedUrls, updateWebhookJoinRestriction(disabledUrls, url, !e.target.checked))}
                                    />
                                    {t("Enabled")}
                                </label>}
                            </div>
                        </div>
                    ))}
                </div>

                <div style={{ display: "flex", gap: "8px" }}>
                    <button className="btn btn-secondary" onClick={addUrl}>
                        + Add URL
                    </button>
                    <button
                        className="btn btn-accent"
                        onClick={handleTestWebhooks}
                        disabled={testing || !hasDestination}
                        title={!hasDestination ? t("Enable a valid Discord webhook first.") : undefined}
                        style={{ opacity: testing || !hasDestination ? 0.6 : 1 }}
                    >
                        {testing ? "Sending..." : "Test Webhooks"}
                    </button>
                </div>
                {delivery && <p role="status" className="form-hint">{delivery}</p>}
            </div>

            <div className="card">
                <div className="card-header">
                    <div className="card-icon">🔗</div>
                    <div>
                        <h3>Private Server Link</h3>
                        <p>{t("Used for reconnects and shared in Discord when your webhook settings allow it.")}</p>
                    </div>
                </div>
                <input
                    className="form-input"
                    id="private-server-link"
                    placeholder="https://www.roblox.com/games/..."
                    style={{ width: "100%" }}
                    value={config.private_server_link || ""}
                    onChange={(e) => handlePrivateServerLinkChange(e.target.value)}
                />
            </div>

            </>}
            {/* Other Biomes */}
            <div className="card">
                <div className="card-header">
                    <div className="card-icon">⚙️</div>
                    <div>
                        <h3>Biome Configuration</h3>
                        <p>{profileAccount ? t("Choose which biomes this account reports. Ping recipients come from the main panel.") : "Configure notifications and individual pings per biome"}</p>
                    </div>
                </div>

                {!profileAccount && <>
                <p id="biome-mention-hint" style={{ fontSize: "13px", color: "var(--text-secondary)", marginBottom: "12px", lineHeight: 1.55 }}>
                    {t("Use ID for a user and &ID for a role. Separate entries with commas, e.g. 12345, &67890. Leave blank for a message without a ping.")}
                </p>
                <p className="form-hint" style={{ color: "#ef4444", fontSize: "13px", fontWeight: 600 }}>
                    {t("Only GLITCHED, DREAMSPACE and CYBERSPACE use @everyone. Admin biomes use the IDs you enter.")}
                </p>
                </>}

                <div>
                    {otherBiomeNames.map(renderBiomeRow)}
                </div>
                {concertNames.length > 0 && (
                    <div>
                        <h3 style={{ margin: "16px 12px 6px" }}>Concerts</h3>
                        {concertNames.map(renderBiomeRow)}
                    </div>
                )}
            </div>
        </>
    );
}
