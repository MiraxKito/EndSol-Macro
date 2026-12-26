import { useEffect, useState } from "react";
import { useConfig } from "../contexts/ConfigContext";
import { BUILTIN_CALIBRATION_PRESETS } from "../data/calibrationPresets";
import { useT } from "../i18n";
import { CALIBRATION_GROUPS, FIELD_HINTS, CoordInput } from "./CalibrationPage";

export function ProfileCalibrationPage({ missing }: { missing: boolean }) {
    const { config, saveCalibration, profileKeys, profileSaving, profileAccount, refreshConfig, waitForSaves,
        profileMarking, profileMarkMessage, markProfileCalibration, isMacroRunning } = useConfig();
    const t = useT();
    const [presetIndex, setPresetIndex] = useState("");
    const [search, setSearch] = useState("");
    const [confirm, setConfirm] = useState(false);
    const [customRect, setCustomRect] = useState<number[]>([]);
    const [custom, setCustom] = useState(false);
    const [busy, setBusy] = useState(false);
    const [message, setMessage] = useState("");
    const currentRect = JSON.stringify(config?._calibration_reference_rect ?? [0,0,1920,1080]);
    useEffect(() => { setCustomRect(JSON.parse(currentRect)); }, [currentRect]);
    if (!config) return null;
    const preset = presetIndex === "" ? undefined : BUILTIN_CALIBRATION_PRESETS[Number(presetIndex)];
    const apply = async () => {
        const payload = custom ? { client_rect: customRect, calibrations: {} } : preset;
        if (!payload || !profileAccount || !await waitForSaves()) return;
        setBusy(true);
        setMessage("");
        try {
            const result = await window.pywebview?.api?.open_profile_preset(profileAccount, payload);
            if (!result?.success) throw new Error(result?.error || "Profile changes could not be saved.");
            await refreshConfig();
            setConfirm(false);
            setCustom(false);
            setMessage(t("Calibration saved for this profile."));
        } catch (error) {
            setMessage(String(error));
        } finally { setBusy(false); }
    };
    const groups = CALIBRATION_GROUPS.map(group => ({ ...group, fields: group.fields.filter(field =>
        profileKeys?.has(field.key) && (t(field.label).toLowerCase().includes(search.toLowerCase()) ||
        field.key.toLowerCase().includes(search.toLowerCase()) || t(group.label).toLowerCase().includes(search.toLowerCase()))) }))
        .filter(group => group.fields.length);
    return <>
        <div className="page-header"><h2>{t("Macro Calibrations")}</h2>
            <p>{t("Coordinates are saved for this account only. Use its actual window size; no automatic scaling is applied.")}</p></div>
        <div className="card">
            <h3>{t("Built-in calibration presets")}</h3>
            <div className="profile-editor-actions">
                <select className="form-input" aria-label={t("Apply a preset to this profile")} value={presetIndex}
                    onChange={e => { setPresetIndex(e.target.value); setConfirm(false); setCustom(false); }}>
                    <option value="">{t("Apply a preset to this profile")}</option>
                    {BUILTIN_CALIBRATION_PRESETS.map((value, i) => <option value={i} key={i}>
                        {t(value.mode)} · {value.resolution} · {value.scale} · {value.client_rect[2]}×{value.client_rect[3]}
                    </option>)}
                </select>
                {!confirm ? <button className="btn btn-accent" disabled={(!preset && !custom) || profileSaving || busy} type="button" onClick={() => setConfirm(true)}>{t("Preview preset")}</button>
                : <><button className="btn btn-accent" disabled={profileSaving || busy} type="button" onClick={() => void apply()}>{t("Apply preset")}</button>
                    <button className="btn btn-secondary" type="button" onClick={() => setConfirm(false)}>{t("Cancel")}</button></>}
            </div>
            {confirm && preset && <p className="form-hint" role="status">{t("This replaces the profile's matching coordinates. Check that the window matches.")} {preset.client_rect.join(" / ")}</p>}
            <p className="form-hint">{t("Saved calibration area")}: {config._calibration_reference_rect?.join(" / ") || t("Not set")}</p>
            <button type="button" className="btn btn-secondary" onClick={() => { setCustom(!custom); setPresetIndex(""); setConfirm(false); }}>{t("Custom calibration area")}</button>
            {custom && <>
                <CoordInput label={t("Custom calibration area")} isRegion value={customRect} onChange={setCustomRect} />
                {confirm && <p className="form-hint">{t("Changing the reference area clears points that are not supplied. Calibrate them again for the new window.")}</p>}
            </>}
            {message && <p role="status" className="form-hint">{message}</p>}
            <p className="form-hint">{t(missing ? "Manual profile calibration is available offline. Open this account's Roblox window to mark points on screen." : "Use Mark a point or Mark a region in this account's window, or enter coordinates manually.")}</p>
            {profileMarking && <p className="form-hint" role="status">{t("Waiting for profile calibration...")}</p>}
            {profileMarkMessage && <p className="form-hint" role="status">{t(profileMarkMessage)}</p>}
        </div>
        <input className="form-input" aria-label={t("Search calibrations")} placeholder={t("Search calibrations")} value={search} onChange={e => setSearch(e.target.value)} />
        {groups.map(group => <details className="card profile-calibration-group" key={group.id} open={search.trim() ? true : undefined}>
            <summary>{t(group.label)} · {group.fields.length}</summary>
            {group.fields.map(field => <div key={field.key}>
                <CoordInput label={t(field.label)} value={config[field.key]} isRegion={field.isRegion}
                    disabled={isMacroRunning || profileSaving || busy || !!profileMarking}
                    onCalibrate={!missing && markProfileCalibration ? () => void markProfileCalibration(field.key) : undefined}
                    onChange={value => void saveCalibration(field.key, value).catch(() => undefined)} />
                {FIELD_HINTS[field.key] && <small className="form-hint">{t(FIELD_HINTS[field.key])}</small>}
            </div>)}
        </details>)}
        {!groups.length && <p className="empty-state">{t("No matching calibrations")}</p>}
    </>;
}
