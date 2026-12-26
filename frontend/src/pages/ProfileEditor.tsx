import { useState } from "react";
import { useConfig } from "../contexts/ConfigContext";
import { ProfileConfigProvider } from "../contexts/ProfileConfigContext";
import { useT } from "../i18n";
import ToggleSwitch from "../components/ToggleSwitch";
import ScheduledRejoin from "../components/ScheduledRejoin";
import FishingPage from "./FishingPage";
import MerchantPage from "./MerchantPage";
import MiscPage from "./MiscPage";
import MovementsPage from "./MovementsPage";
import AutoPopBuffPage from "./AutoPopBuffPage";
import JakeCraftPage from "./JakeCraftPage";
import PotionCraftPage from "./PotionCraftPage";
import AurasPage from "./AurasPage";
import WebhookPage from "./WebhookPage";
import { ProfileCalibrationPage } from "./ProfileCalibrationPage";

const sections = [
    ["overview", "Profile settings"], ["fishing", "Fishing"], ["merchant", "Merchant"],
    ["actions", "Automated Actions"], ["movement", "Movements"], ["buff", "Auto Pop Buff"],
    ["jake", "Auto Jake Craft"], ["potion", "Potion Crafting"], ["alerts", "Account alerts"],
    ["calibration", "Macro Calibrations"],
] as const;
type Section = typeof sections[number][0];

type Account = { user_id: string; username: string; missing?: boolean; saved?: boolean };
type Props = { profile: Account; onClose: () => void; onUpdated: () => Promise<void> };

export function ProfilePanel({ profile, onClose, onUpdated }: Props) {
    const t = useT();
    const { config, error, profileKeys, profileSaving, profileSaveError, clearProfileSaveError, profileMarking,
        waitForSaves, saveConfig, refreshConfig, isMacroRunning } = useConfig();
    const [section, setSection] = useState<Section>("overview");
    const [confirmDelete, setConfirmDelete] = useState(false);
    const [confirmCopy, setConfirmCopy] = useState<"settings" | "all" | null>(null);
    const [working, setWorking] = useState(false);
    const [message, setMessage] = useState("");
    const close = async () => {
        if (!await waitForSaves()) {
            setMessage(t("Resolve the failed save before leaving, or dismiss the error to keep the last saved settings."));
            return;
        }
        await onUpdated();
        onClose();
    };
    const remove = async () => {
        if (isMacroRunning || !profile.missing || working || !await waitForSaves()) return;
        setWorking(true);
        try {
            const result = await window.pywebview?.api?.open_profile_delete(profile.user_id);
            if (!result?.success) throw new Error(result?.error || "Profile could not be deleted.");
            await onUpdated();
            onClose();
        } catch (err) {
            setMessage(String(err));
        } finally {
            setWorking(false);
        }
    };
    const save = (key: string, value: unknown) => {
        if (config && profileKeys?.has(key)) void saveConfig({ ...config, [key]: value }).catch(() => undefined);
    };
    const alertOverrides = (config?.profile_alert_overrides || {}) as Record<string, unknown>;
    const override = (key: string, value: unknown) => {
        const next = { ...alertOverrides };
        if (value === undefined) delete next[key];
        else next[key] = value;
        save("profile_alert_overrides", next);
    };
    const toggle = (key: string, label: string, description?: string) =>
        profileKeys?.has(key) && <ToggleSwitch label={t(label)} description={description ? t(description) : undefined}
            checked={config?.[key] === true} onChange={value => save(key, value)} />;
    const copy = async (all: boolean) => {
        if (isMacroRunning || working || !await waitForSaves()) return;
        setWorking(true);
        try {
            const result = await window.pywebview?.api?.open_profile_edit(profile.user_id, all ? "copy" : "copy_settings", true);
            if (!result?.success) throw new Error(result?.error || "Profile changes could not be saved.");
            await refreshConfig();
            await onUpdated();
            setMessage(t("Profile settings copied."));
            setConfirmCopy(null);
        } catch (err) {
            setMessage(String(err));
        } finally {
            setWorking(false);
        }
    };
    return <section className="profile-editor" aria-label={t("Account profile")}>
        <header className="card profile-editor-heading">
            <div className="profile-identity">
                <span className="profile-avatar" aria-hidden="true">@</span>
                <div><h2>{profile.username}</h2><p>{t("Independent account settings")} · {t(profile.missing ? "Offline" : "Roblox window available")}</p></div>
            </div>
            <div className="profile-editor-actions">
                <span role="status">{t(profileSaving ? "Saving profile..." : profileSaveError ? "Save failed" : "Saved settings")}</span>
                <button className="btn btn-secondary" type="button" disabled={working || !!profileMarking} onClick={() => void close()}>{t("Back to accounts")}</button>
            </div>
        </header>
        {profileSaveError && <div className="card" role="alert">
            <p>{t("Profile changes could not be saved.")} {profileSaveError}</p>
            <button type="button" className="btn btn-secondary" onClick={clearProfileSaveError}>{t("Dismiss")}</button>
        </div>}
        {message && <p className="form-hint" role="status">{message}</p>}
        {error ? <div className="card" role="alert"><p>{error}</p><button className="btn" onClick={() => void refreshConfig()}>{t("Retry")}</button></div>
        : !config ? <p className="empty-state">{t("Loading profile settings...")}</p> : <>
            <nav className="profile-editor-tabs" aria-label={t("Profile sections")}>
                {sections.map(([key, title]) => <button key={key} type="button" className={section === key ? "btn btn-accent" : "btn"}
                    aria-pressed={section === key} onClick={() => setSection(key)}>{t(title)}</button>)}
            </nav>
            {isMacroRunning && <p className="info-banner">{t("Stop the cycle to edit a profile.")}</p>}
            <fieldset disabled={isMacroRunning || working || !!profileMarking} className="profile-editor-fields">
                {section === "overview" && <>
                    <div className="card">
                        <div className="card-header"><div><h3>{t("Profile settings")}</h3>
                            <p>{t("Changes here only affect this account. Saved profiles remain available when Roblox is closed.")}</p></div></div>
                        {toggle("profile_walk_to_task", "Walk to the activity if missing")}
                        {toggle("profile_do_paths", "Scheduled custom paths", "Use the shared saved paths for this account. Record and assign paths in the main panel.")}
                        {toggle("auto_reconnect", "Auto Reconnect")}
                        {toggle("enable_idle_mode", "Enable Idle Mode")}
                        {toggle("azerty_mode", "AZERTY Keyboard Mode (experimental)")}
                        {toggle("zoom_out_on_reconnect", "Zoom out camera on reconnect")}
                        {toggle("reset_on_rare", "Reset on rare biomes")}
                        {toggle("enable_buff_glitched", "Enable buff in Glitched or Dreamspace")}
                        {toggle("teleport_back_to_limbo", "Return to Limbo after a rare biome")}
                        {!!profileKeys?.has("scheduled_rejoin_enabled") && <ScheduledRejoin />}
                        {toggle("auto_roblox_fullscreen", "Make Roblox instance on fullscreen")}
                        {toggle("min_graphics_on_reconnect", "Minimum Roblox graphics on reconnect")}
                        <p className="form-hint">{t("Use a matching calibration for this window. Application-wide restart uses the main panel.")}</p>
                    </div>
                    <div className="card">
                        <h3>{t("Copy settings from the main account")}</h3>
                        <p className="form-hint">{t("Copy only when you want to replace this account's settings. Calibration must match its Roblox window.")}</p>
                        <div className="profile-editor-actions">
                            {confirmCopy ? <>
                                <strong>{t("Replace this profile's settings?")}</strong>
                                <button className="btn btn-accent" type="button" onClick={() => void copy(confirmCopy === "all")}>{t("Confirm")}</button>
                                <button className="btn btn-secondary" type="button" onClick={() => setConfirmCopy(null)}>{t("Cancel")}</button>
                            </> : <>
                                <button className="btn btn-secondary" type="button" onClick={() => setConfirmCopy("settings")}>{t("Copy task settings only")}</button>
                                <button className="btn btn-secondary" type="button" onClick={() => setConfirmCopy("all")}>{t("Copy current task settings and calibration")}</button>
                            </>}
                        </div>
                    </div>
                    {profile.saved !== false && <div className="card">
                        <h3>{t("Delete profile")}</h3>
                        <p className="form-hint">{t("Deletes only this account's saved macro settings, not its Roblox login or the main account.")}</p>
                        {!profile.missing && <p className="form-hint">{t("Close this account's Roblox window before deleting its profile.")}</p>}
                        {confirmDelete ? <div className="profile-editor-actions">
                            <strong>{t("Delete this saved profile?")}</strong>
                            <button className="btn btn-stop" type="button" onClick={() => void remove()}>{t("Delete profile")}</button>
                            <button className="btn btn-secondary" type="button" onClick={() => setConfirmDelete(false)}>{t("Cancel")}</button>
                        </div> : <button className="btn btn-stop" type="button" disabled={!profile.missing} onClick={() => setConfirmDelete(true)}>{t("Delete profile")}</button>}
                    </div>}
                </>}
                {section === "fishing" && <FishingPage />}
                {section === "merchant" && <MerchantPage />}
                {section === "actions" && <MiscPage />}
                {section === "movement" && <MovementsPage />}
                {section === "buff" && <AutoPopBuffPage />}
                {section === "jake" && <JakeCraftPage />}
                {section === "potion" && <PotionCraftPage />}
                {section === "alerts" && <>
                <div className="card">
                    <div className="card-header"><div><h3>{t("Account alerts")}</h3>
                        <p>{t("Discord destinations and ping recipients are shared with the main panel. Choose which activity from this account is reported.")}</p></div></div>
                    {toggle("profile_watch_biome", "Biome alerts")}
                    {toggle("profile_watch_aura", "Aura alerts")}
                    {toggle("profile_watch_disconnect", "Disconnect alerts")}
                    {profileKeys?.has("profile_alert_overrides") && <details className="profile-section">
                        <summary>{t("Background alerts")}</summary>
                        <p className="form-hint">{t("These overrides apply when this account is not selected for full automation.")}</p>
                        {([["multi_instance_alert_rare_biomes_only","Rare biomes only"],["enable_aura_detection","Aura alerts"]] as const).map(([key,title]) =>
                            <label key={key} className="form-group"><span className="form-label">{t(title)}</span>
                                <select className="form-input" value={alertOverrides[key] === undefined ? "inherit" : String(alertOverrides[key])}
                                    onChange={e => override(key,e.target.value === "inherit" ? undefined : e.target.value === "true")}>
                                    <option value="inherit">{t("Use global setting")}</option>
                                    <option value="true">{t("Enabled")}</option><option value="false">{t("Disabled")}</option>
                                </select>
                            </label>)}
                        <label className="form-group"><span className="form-label">{t("Aura rarity threshold")}</span>
                            <input className="form-input" type="number" min={0} step={1}
                                key={String(alertOverrides.multi_instance_aura_min_rarity ?? "")}
                                defaultValue={String(alertOverrides.multi_instance_aura_min_rarity ?? "")}
                                placeholder={t("Use global setting")}
                                onBlur={e => {
                                    if (!e.currentTarget.value.trim()) override("multi_instance_aura_min_rarity", undefined);
                                    else if (Number.isSafeInteger(e.currentTarget.valueAsNumber) && e.currentTarget.valueAsNumber >= 0)
                                        override("multi_instance_aura_min_rarity", e.currentTarget.valueAsNumber);
                                }} />
                            <small className="form-hint">{t("Leave the threshold empty to use the global setting.")}</small>
                        </label>
                    </details>}
                </div>
                <AurasPage />
                {profileKeys?.has("biome_notifier") && <WebhookPage />}
                </>}
                {section === "calibration" && <ProfileCalibrationPage missing={!!profile.missing} />}
            </fieldset>
        </>}
    </section>;
}

export default function ProfileEditor(props: Props) {
    return <ProfileConfigProvider key={props.profile.user_id} account={props.profile.user_id} username={props.profile.username}>
        <ProfilePanel {...props} />
    </ProfileConfigProvider>;
}
