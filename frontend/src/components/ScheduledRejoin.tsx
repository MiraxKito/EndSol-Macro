import { useEffect, useRef } from "react";
import { useConfig } from "../contexts/ConfigContext";
import { useT } from "../i18n";
import { openPanelSetting } from "../utils/desktop";
import ToggleSwitch from "./ToggleSwitch";

const clock = /^([01]\d|2[0-3]):[0-5]\d$/;

export default function ScheduledRejoin() {
    const { config, saveConfig, profileAccount } = useConfig();
    const t = useT();
    const field = useRef<HTMLInputElement>(null);
    const time = clock.test(config?.scheduled_rejoin_time) ? config?.scheduled_rejoin_time : "12:00";
    useEffect(() => {
        if (field.current && field.current !== document.activeElement) field.current.value = time;
    }, [time]);
    if (!config) return null;

    const enabled = config.scheduled_rejoin_enabled === true;
    const daily = config.scheduled_rejoin_mode === "daily";
    const raw = Number(config.scheduled_rejoin_minutes);
    const interval = Number.isInteger(raw) && raw >= 30 && raw <= 720 ? raw : 180;
    const hours = Math.floor(interval / 60);
    const minutes = interval % 60;
    const hasServer = Boolean(config.private_server_link?.trim());
    const set = (key: string, value: string | number | boolean) => {
        void saveConfig({ ...config, [key]: value }).catch(() => undefined);
    };

    const restartHours = config.scheduled_app_restart_hours ?? 6;
    return <>
        <ToggleSwitch id="scheduled-rejoin" label={t("Scheduled Rejoin")}
            description={t(profileAccount ? "Rejoin this account through its saved launcher and server selection." : "Rejoin your private server while the macro runs. Auto Reconnect can stay off.")}
            checked={enabled} onChange={value => set("scheduled_rejoin_enabled", value)} />
        {enabled && <div className="rejoin-options">
            <div className="rejoin-fields">
                <label>
                    {t("Schedule")}
                    <select className="form-input" value={daily ? "daily" : "interval"}
                        onChange={e => set("scheduled_rejoin_mode", e.currentTarget.value)}>
                        <option value="interval">{t("Every interval")}</option>
                        <option value="daily">{t("Once a day")}</option>
                    </select>
                </label>
                {daily ? <label>
                    {t("Device time")}
                    <input className="form-input" ref={field} type="time" step={60}
                        defaultValue={time} required
                        onKeyDown={e => { if (e.key === "Enter") e.currentTarget.blur(); }}
                        onChange={e => {
                            const value = e.currentTarget.value;
                            if (clock.test(value) && value !== time) set("scheduled_rejoin_time", value);
                        }}
                        onBlur={e => {
                            const field = e.currentTarget;
                            if (!clock.test(field.value)) field.value = time;
                        }} />
                </label> : <>
                    <label>
                        {t("Hours")}
                        <select className="form-input" value={hours}
                            onChange={e => {
                                const total = Number(e.currentTarget.value) * 60 + minutes;
                                set("scheduled_rejoin_minutes", Math.max(30, Math.min(720, total)));
                            }}>
                            {Array.from({ length: 13 }, (_, h) => <option key={h} value={h}>{h}</option>)}
                        </select>
                    </label>
                    <label>
                        {t("Minutes")}
                        <select className="form-input" value={minutes} disabled={hours === 12}
                            onChange={e => set("scheduled_rejoin_minutes", hours * 60 + Number(e.currentTarget.value))}>
                            {Array.from({ length: hours === 0 ? 30 : hours === 12 ? 1 : 60 }, (_, i) => {
                                const minute = hours === 0 ? i + 30 : i;
                                return <option key={minute} value={minute}>{String(minute).padStart(2, "0")}</option>;
                            })}
                        </select>
                    </label>
                </>}
            </div>
            <p>{daily
                ? t("Uses this device’s clock. If the time has passed when you start, the next rejoin is tomorrow.")
                : t("30 minutes to 12 hours from startup or your last rejoin.")}</p>
            <p>{t("Waits for the current action, Idle Mode or a rare biome to end.")}</p>
            {!profileAccount && !hasServer && <p className="rejoin-warning" role="status">{t("Add your private server link first. Without it, the macro won’t leave the game.")}</p>}
            {!profileAccount && <div className="rejoin-actions">
                <button type="button" className="btn btn-secondary" onClick={() => openPanelSetting("webhook", "private-server-link")}>
                    {t("Private Server Link")}
                </button>
                <button type="button" className="btn btn-secondary" onClick={() => openPanelSetting("misc", "reconnect-calibration")}>
                    {t("Join button calibration")}
                </button>
            </div>}
        </div>}
        {!profileAccount && <><ToggleSwitch id="scheduled-app-restart" label={t("Scheduled App Restart")}
            description={t("Reopen EndSol during an active macro cycle, then resume without closing Roblox.")}
            checked={config.scheduled_app_restart_enabled === true}
            onChange={value => set("scheduled_app_restart_enabled", value)} />
        {config.scheduled_app_restart_enabled === true && <div className="rejoin-options"><div className="rejoin-fields">
            <label>{t("Hours")}<input type="number" min={1} max={168} step={1} className="form-input"
                key={restartHours} defaultValue={restartHours}
                onKeyDown={e => { if (e.key === "Enter") e.currentTarget.blur(); }}
                onBlur={e => {
                    const value = Number(e.currentTarget.value);
                    if (Number.isInteger(value) && value >= 1 && value <= 168) set("scheduled_app_restart_hours", value);
                    else e.currentTarget.value = String(restartHours);
                }} /></label>
        </div></div>}</>}
    </>;
}
