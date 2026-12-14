import { useConfig } from "../contexts/ConfigContext";
import { useState, useEffect, useMemo, useRef, type ReactNode } from "react";
import { isTrackedBiome } from "../data/biomes";
import { useT } from "../i18n";
import AuraNameInput from "../components/AuraNameInput";
import { isDiscordWebhookUrl, looksLikeWebhookUrl } from "../utils/webhookGuard";
import { openPanelSetting } from "../utils/desktop";
import "./CustomizationPage.css";

const limit = 300;
const clean = (value: string) => value.replace(/[@\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f\u200b\u200c\u200d\ufeff]/g, "").slice(0, limit);
const hexCode = (value: string) => /^#[0-9a-f]{6}$/i.test(value);
function colorValue(value?: string | number) {
    if (typeof value === "number") return "#" + (value & 0xFFFFFF).toString(16).padStart(6, "0");
    return (value || "#ffffff").trim().replace(/^0x/i, "#");
}

type BiomeData = { color: string; thumbnail_url: string; display_name?: string; name?: string };
type Phase = "start" | "end";
type Embed = { title?: string; description?: string; color?: number; content?: string; error?: string; notifications_enabled?: boolean };
type Draft = Partial<Pick<BiomeData, "color" | "thumbnail_url">> & {
    start_title?: string; start_description?: string; end_title?: string; end_description?: string;
};
type ThumbnailCheck = { level: "ok" | "warn" | "error"; message: string; url?: string };

function checkBiomeThumbnail(raw: string): ThumbnailCheck {
    const text = raw.trim();
    if (!text) return { level: "warn", message: "No custom thumbnail." };
    if (looksLikeWebhookUrl(text)) return { level: "error", message: "Never use a Discord webhook URL as an image." };
    let url: URL;
    try {
        url = new URL(text);
        if (url.protocol !== "https:" || url.username || url.password) throw Error();
    } catch { return { level: "error", message: "Use a public HTTPS image URL." }; }
    const host = url.hostname.toLowerCase();
    if (/maxstellar|(?:^|\.)fandom\.com$|(?:^|\.)wikia\.nocookie\.net$|static\.wikia|fandomusercontent/.test(host)) {
        return { level: "error", message: "Discord cannot load this host. Try the EndSol or OysterDetector image repository." };
    }
    const known = /^(?:cdn\.jsdelivr\.net\/gh|cdn\.statically\.io\/gh|raw\.githubusercontent\.com)\/(?:MiraxKito\/EndSol-Macro|vexsyx\/OysterDetector)(?:\/|@)/i;
    if (known.test(url.host + url.pathname)) {
        return { level: "ok", message: "EndSol or OysterDetector image link.", url: url.href };
    }
    return { level: "warn", message: "External image. Discord needs to be able to open it without signing in.", url: url.href };
}

function inline(text: string) {
    const parts: ReactNode[] = [];
    const pattern = /(\*\*[^*]+\*\*)|(\[[^\]]+\]\([^)]+\))|(<t:\d+:[tTdDfFR]>)/g;
    let last = 0;
    for (const match of text.matchAll(pattern)) {
        const offset = match.index ?? 0;
        if (offset > last) parts.push(text.slice(last, offset));
        if (match[1]) parts.push(<b key={offset}>{match[1].slice(2, -2)}</b>);
        if (match[2]) parts.push(<span className="embed-link" key={offset}>{match[2].split("](")[0].slice(1)}</span>);
        if (match[3]) {
            const date = new Date(Number(match[3].split(":")[1]) * 1000);
            parts.push(<time key={offset}>{date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</time>);
        }
        last = offset + match[0].length;
    }
    parts.push(text.slice(last));
    return parts;
}

function EmbedPreview({ embed, image }: { embed: Embed; image?: ThumbnailCheck }) {
    const t = useT();
    const [approved, setApproved] = useState("");
    const [broken, setBroken] = useState("");
    const content = embed.content?.replace(/<@&\d+>/g, "@role").replace(/<@!?\d+>/g, "@user");
    const show = !!image?.url && (image.level === "ok" || approved === image.url);
    return <div className="embed-card" data-no-i18n>
        <div className="embed-sender">EndSol Macro</div>
        {content && <span className="embed-mentions">{content}</span>}
        <div className="embed-body" style={{ borderColor: colorValue(embed.color) }}>
            {show && image?.url && broken !== image.url && <img alt="" src={image.url}
                loading="lazy" referrerPolicy="no-referrer" onError={() => setBroken(image.url!)} />}
            {embed.title && <strong>{embed.title}</strong>}
            {String(embed.description || "").split("\n").map((raw, index) => {
                const stamp = /^<t:(\d+):F>/.exec(raw.trim());
                if (stamp) return <time key={index}>{new Date(Number(stamp[1]) * 1000).toLocaleString()}</time>;
                const line = raw.replace(/^>\s?/, "");
                if (/^#{1,4}\s/.test(line)) return <h4 key={index}>{inline(line.replace(/^#{1,4}\s+/, ""))}</h4>;
                return <div key={index}>{line ? inline(line) : <br />}</div>;
            })}
        </div>
        {image?.url && !show && <button className="btn btn-secondary" type="button" onClick={() => setApproved(image.url!)}>
            {t("Load external image")}
        </button>}
        {image?.url && broken === image.url && <p>{t("The preview could not load this image.")}</p>}
    </div>;
}

export default function CustomizationPage({ active = true }: { active?: boolean } = {}) {
    const { config, saveConfig, waitForSaves } = useConfig();
    const t = useT();
    const [catalog, setCatalog] = useState<Record<string, BiomeData>>({});
    const [loadError, setLoadError] = useState(false);
    const [refresh, setRefresh] = useState(0);
    const [selectedBiome, setSelectedBiome] = useState("");
    const [previewIndex, setPreviewIndex] = useState(0);
    const [phase, setPhase] = useState<Phase>("start");
    const [auraMode, setAuraMode] = useState(false);
    const [auraName, setAuraName] = useState("");
    const [drafts, setDrafts] = useState<Record<string, Draft>>({});
    const [preview, setPreview] = useState<Embed | null>(null);
    const [sending, setSending] = useState(false);
    const [saving, setSaving] = useState(false);
    const [feedback, setFeedback] = useState("");
    const action = useRef(0);

    useEffect(() => {
        const clear = () => {
            action.current++;
            setDrafts({});
            setFeedback("");
            setPreviewIndex(0);
            setRefresh(count => count + 1);
        };
        window.addEventListener("endsol:replace-profile", clear);
        return () => window.removeEventListener("endsol:replace-profile", clear);
    }, []);

    const ready = !!config;
    useEffect(() => {
        if (!active || !ready || auraMode) return;
        let current = true;
        const fetchCatalog = async () => {
            try {
                const data = await window.pywebview?.api?.get_full_biome_data?.() as Record<string, BiomeData>;
                if (!current) return;
                const keys = Object.keys(data ?? {}).filter(isTrackedBiome).sort();
                setLoadError(!keys.length);
                if (!keys.length) return;
                setCatalog(data);
                setSelectedBiome(previous => keys.includes(previous) ? previous : keys[0]);
            } catch { if (current) setLoadError(true); }
        };
        void fetchCatalog();
        return () => { current = false; };
    }, [active, ready, auraMode, refresh]);

    const keys = useMemo(() => Object.keys(catalog).filter(isTrackedBiome).sort(), [catalog]);
    const rawUrls = config?.webhook_urls?.length ? config.webhook_urls : config?.webhook_url;
    const saved: unknown[] = Array.isArray(rawUrls) ? rawUrls : [rawUrls];
    const urls = Array.from(new Set(saved.filter((url): url is string => typeof url === "string")
        .map(url => url.trim()).filter(Boolean)));
    const disabled = new Set((Array.isArray(config?.webhook_disabled_urls) ? config.webhook_disabled_urls : [])
        .map((url: unknown) => String(url).trim()));
    const endpoints = urls.map((url, index) => ({ index, url })).filter(({ url }) =>
        isDiscordWebhookUrl(url) && !disabled.has(url));
    const endpoint = previewIndex < endpoints.length ? previewIndex : 0;
    const draft = drafts[selectedBiome];
    const item = { ...catalog[selectedBiome], ...config?.custom_biome_overrides?.[selectedBiome], ...draft };
    const custom = config?.custom_webhook_messages?.[selectedBiome] ?? {};
    const titleKey = phase === "start" ? "start_title" : "end_title";
    const descKey = phase === "start" ? "start_description" : "end_description";
    const title = String(draft?.[titleKey] ?? custom[titleKey] ?? "");
    const description = String(draft?.[descKey] ?? custom[descKey] ?? custom[phase] ?? "");
    const color = draft?.color ?? colorValue(item.color);
    const thumbnail = String(item.thumbnail_url ?? "");
    const health = checkBiomeThumbnail(thumbnail);
    const blocked = !hexCode(color) || looksLikeWebhookUrl(thumbnail);
    const effectiveColor = hexCode(color) ? color : undefined;
    const context = JSON.stringify([config?.private_server_link, config?.biome_notifier?.[selectedBiome],
        config?.biome_pings?.[selectedBiome], config?.webhook_rare_join_only_urls, endpoints[endpoint]?.url]);
    const name = auraMode ? auraName.trim() : selectedBiome;
    useEffect(() => {
        action.current++;
        setFeedback("");
    }, [selectedBiome, phase, auraMode, endpoint]);
    useEffect(() => {
        setPreview(null);
        if (!active || !ready || !name) return;
        const api = window.pywebview?.api;
        if (!api || !(auraMode ? api.preview_aura_webhook : api.preview_biome_webhook)) {
            setPreview({ error: "Preview unavailable." });
            return;
        }
        let current = true;
        const timer = setTimeout(async () => {
            try {
                const raw = auraMode ? await api.preview_aura_webhook(name) :
                    await api.preview_biome_webhook(name, phase, title, description, effectiveColor, endpoint);
                const result = typeof raw === "string" ? JSON.parse(raw) : raw;
                if (current) setPreview(result && !result.error ? result : { error: "Preview unavailable." });
            } catch { if (current) setPreview({ error: "Preview unavailable." }); }
        }, 240);
        return () => { current = false; clearTimeout(timer); };
    }, [active, ready, name, auraMode, phase, title, description, effectiveColor, endpoint, context, refresh]);

    const edit = (changes: Draft) => {
        action.current++;
        setFeedback("");
        setDrafts(prev => ({ ...prev, [selectedBiome]: { ...prev[selectedBiome], ...changes } }));
    };
    const removeDraft = () => setDrafts(all => {
        if (!draft || all[selectedBiome] !== draft) return all;
        const next = { ...all };
        delete next[selectedBiome];
        return next;
    });

    const save = async () => {
        if (!config || saving || !draft || blocked) return;
        const id = ++action.current;
        const style = { ...config.custom_biome_overrides?.[selectedBiome] };
        const message = { ...custom };
        if (draft.color !== undefined) style.color = draft.color;
        if (draft.thumbnail_url !== undefined) style.thumbnail_url = draft.thumbnail_url.trim();
        for (const key of ["start_title", "start_description", "end_title", "end_description"] as const) {
            const value = draft[key];
            if (value !== undefined) message[key] = clean(value).trim();
        }
        setSaving(true);
        setFeedback("");
        try {
            const next = { ...config };
            if (draft.color !== undefined || draft.thumbnail_url !== undefined)
                next.custom_biome_overrides = { ...config.custom_biome_overrides, [selectedBiome]: style };
            if (Object.keys(message).length)
                next.custom_webhook_messages = { ...config.custom_webhook_messages, [selectedBiome]: message };
            await saveConfig(next);
            removeDraft();
            if (id === action.current) setFeedback(t("Biome settings saved."));
        } catch { if (id === action.current) setFeedback(t("Could not save. Your edits are still here.")); }
        finally { setSaving(false); }
    };

    const send = async () => {
        if (sending || saving || draft || !name || !endpoints.length || auraMode) return;
        const id = ++action.current;
        setSending(true);
        setFeedback("");
        try {
            if (!await waitForSaves() || id !== action.current) return;
            const result = await window.pywebview?.api?.send_webhook?.(selectedBiome, "Test", phase, "");
            if (id !== action.current) return;
            if (typeof result?.sent === "number" && result.total > 0) {
                setFeedback(t("Delivered") + ": " + result.sent + " / " + result.total);
            } else setFeedback(t("Could not confirm delivery. Check the log."));
        } catch { if (id === action.current) setFeedback(t("Could not confirm delivery. Check the log.")); }
        finally { setSending(false); }
    };

    if (!config || !active) return null;
    return <main className="webhook-designer">
        <div className="page-header">
            <h2>{t("Discord Webhook Customization")}</h2>
            <p>{t("Preview a message without sending it. Set recipients and mentions on the Webhook tab.")}</p>
        </div>
        <div className="designer-nav">
            <button type="button" className="btn" aria-pressed={!auraMode} onClick={() => setAuraMode(false)}>{t("Biomes")}</button>
            <button type="button" className="btn" aria-pressed={auraMode} onClick={() => setAuraMode(true)}>{t("Aura Embed Preview")}</button>
            <button type="button" className="btn btn-secondary" onClick={() => openPanelSetting(auraMode ? "auras" : "webhook")}>
                {t(auraMode ? "Aura settings" : "Webhook settings")}
            </button>
        </div>
        {!auraMode && loadError && <div role="status" className="designer-line">
            {t("Could not load biomes.")}
            <button className="btn" type="button" onClick={() => setRefresh(count => count + 1)}>{t("Retry")}</button>
        </div>}
        <div className="designer-grid">
            {auraMode ? <section className="card">
                <label htmlFor="preview-aura">{t("Aura name")}</label>
                <AuraNameInput className="form-input" id="preview-aura" placeholder={t("Type an aura name, e.g. Monsoon")}
                    value={auraName} onValueChange={setAuraName} />
                <p>{t("This shows the embed only. It does not send an alert or mention anyone.")}</p>
            </section> : <section className="card">
                <div className="designer-line">
                    <label htmlFor="designer-biome">{t("Biome")}</label>
                    <select className="form-input" id="designer-biome" value={selectedBiome}
                        onChange={event => setSelectedBiome(event.target.value)}>
                        {keys.map(key => <option key={key} value={key}>
                            {catalog[key].display_name || catalog[key].name || key}{drafts[key] ? " *" : ""}
                        </option>)}
                    </select>
                </div>
                {selectedBiome && <>
                    <div className="designer-switch">
                        {(["start", "end"] as const).map(value => <button key={value} type="button" className="btn"
                            aria-pressed={phase === value} onClick={() => setPhase(value)}>
                            {t(value === "start" ? "Biome started" : "Biome ended")}
                        </button>)}
                    </div>
                    <label htmlFor="designer-title">{t("Title")}</label>
                    <input id="designer-title" className="form-input" value={title} maxLength={limit}
                        onChange={e => edit({ [titleKey]: clean(e.target.value) })}
                        placeholder={t("Optional Discord embed title")} />
                    <label htmlFor="designer-desc">{t("Description")} <small>{description.length}/{limit}</small></label>
                    <textarea id="designer-desc" className="form-input" value={description} maxLength={limit}
                        onChange={e => edit({ [descKey]: clean(e.target.value) })}
                        placeholder={t("Optional custom description")} />
                    <p>{t("Leave blank for the original message. Mentions are removed.")}</p>
                    <label htmlFor="designer-color">{t("Embed color")}</label>
                    <div className="designer-line">
                        <input type="color" aria-label={t("Pick a color")} value={effectiveColor ?? "#ffffff"}
                            onChange={event => edit({ color: event.target.value })} />
                        <input className="form-input" id="designer-color" spellCheck={false} aria-invalid={!effectiveColor}
                            value={color} maxLength={7} placeholder="#FFFFFF" onChange={event => edit({ color: event.target.value })} />
                    </div>
                    {!effectiveColor && <p role="alert">{t("Enter a six-digit hex color, e.g. #7C5BF5.")}</p>}
                    {phase === "start" && <>
                        <label htmlFor="designer-image">{t("Thumbnail URL")}</label>
                        <input type="text" className="form-input" id="designer-image" value={thumbnail}
                            autoComplete="off" spellCheck={false} placeholder="https://..."
                            onChange={event => edit({ thumbnail_url: event.target.value })} />
                        <p data-level={health.level}>{t(health.message)}</p>
                    </>}
                    <div className="designer-actions">
                        <button className="btn btn-accent" type="button" disabled={saving || !draft || blocked}
                            onClick={save}>{t(saving ? "Saving…" : "Save Configuration")}</button>
                        <button className="btn btn-secondary" type="button" disabled={!draft || saving}
                            onClick={() => { removeDraft(); setFeedback(""); }}>{t("Discard")}</button>
                    </div>
                    {Object.keys(drafts).length > 0 && <p>{t("An asterisk marks unsaved biomes. Save applies both messages for the selected biome.")}</p>}
                    {feedback && <p role="status">{feedback}</p>}
                </>}
            </section>}

            <section className="card designer-preview">
                <div className="designer-line">
                    <h3>{t("Preview")}</h3>
                    {!auraMode && endpoints.length > 1 && <select className="form-input" value={endpoint}
                        aria-label={t("Preview webhook")} onChange={event => setPreviewIndex(Number(event.target.value))}>
                        {endpoints.map(({ index }, i) => <option key={index} value={i}>
                            {t("Webhook URL")} {index + 1}
                        </option>)}
                    </select>}
                </div>
                {!name ? <p>{t(auraMode ? "Choose an aura to see its message." : "Select a biome.")}</p>
                    : !preview ? <p>{t("Updating preview…")}</p>
                    : preview.error ? <p role="status">{t(preview.error)}</p>
                    : <EmbedPreview key={name} embed={preview} image={!auraMode && phase === "start" ? health : undefined} />}
                {!auraMode && <>
                    {preview?.notifications_enabled === false && <p data-level="warn">{t("Automatic notifications are off for this event.")}</p>}
                    <p>{t("The test goes to all enabled webhooks, without mentions.")}</p>
                    {phase === "start" && config.private_server_link && <p data-level="warn">
                        {t("A test can share your private server link. Check each webhook’s Join Server setting before sending.")}
                    </p>}
                    {!endpoints.length && <p>{t("Enable a valid Discord webhook first.")}</p>}
                    {draft && <p>{t("Save this biome before sending a test.")}</p>}
                    <button className="btn btn-secondary" type="button" onClick={send}
                        disabled={sending || saving || !!draft || !name || !endpoints.length}>
                        {t(sending ? "Sending..." : "Send Test Webhook")}
                    </button>
                </>}
            </section>
        </div>
    </main>;
}
