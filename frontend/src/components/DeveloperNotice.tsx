import { useEffect, useRef, useState } from "react";
import { COMMUNITY_URL, ROBLOX_PROFILE } from "../data/projectLinks";
import { useT } from "../i18n";

export default function DeveloperNotice() {
    const t = useT();
    const dialog = useRef<HTMLDialogElement>(null);
    const [confirming, setConfirming] = useState(false);
    const [saving, setSaving] = useState(false);
    const [saveFailed, setSaveFailed] = useState(false);

    useEffect(() => {
        let active = true;
        const load = async () => {
            try {
                const seen = await window.pywebview?.api?.get_developer_notice_seen?.();
                if (active && seen === false && dialog.current && !dialog.current.open) {
                    dialog.current.showModal();
                    dialog.current.querySelector("h2")?.focus();
                }
            } catch (error) {
                console.error("Could not load developer notice status", error);
            }
        };
        void load();
        return () => { active = false; };
    }, []);

    const showConfirmation = (value: boolean) => {
        if (saving) return;
        setSaveFailed(false);
        setConfirming(value);
    };

    useEffect(() => {
        if (dialog.current?.open) dialog.current.querySelector("h2")?.focus();
    }, [confirming]);

    const dismiss = async () => {
        if (!confirming || saving) return;
        setSaving(true);
        setSaveFailed(false);
        try {
            const saved = await window.pywebview?.api?.dismiss_developer_notice?.();
            if (saved === true) dialog.current?.close();
            else setSaveFailed(true);
        } catch {
            setSaveFailed(true);
        } finally {
            setSaving(false);
        }
    };

    return (
        <dialog
            ref={dialog}
            className="developer-notice"
            aria-labelledby="developer-notice-title"
            onKeyDown={e => {
                // A native dialog cancel event can be non-cancelable in WebView.
                if (e.key === "Escape") {
                    e.preventDefault();
                    if (confirming) showConfirmation(false);
                }
            }}
            onCancel={e => {
                e.preventDefault();
                if (confirming) showConfirmation(false);
            }}
        >
            {["tl", "tr", "bl", "br"].map(pos => <span key={pos} className={`corner-bracket ${pos}`} aria-hidden="true" />)}
            <div className="developer-notice-body">
                <header>
                    <svg width="40" height="40" viewBox="-20 -20 40 40" fill="none" stroke="currentColor"
                        strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                        {[0, 60, 120, 180, 240, 300].map(angle =>
                            <path key={angle} transform={`rotate(${angle})`} d="M0 -18V-6L5.2 -3M-4 -14L0 -10L4 -14" />)}
                    </svg>
                    <div>
                        <span>{t("A note from the developer")}</span>
                        <h2 id="developer-notice-title" tabIndex={-1}>
                            {confirming ? t("Are you sure you want to close this notice?") : "Merry Christmas!"}
                        </h2>
                    </div>
                </header>
                {confirming ? <>
                    <p>{t("This notice won’t appear the next time you start EndSol.")}</p>
                    {saveFailed && <p role="alert">{t("Could not save your choice. Please try again.")}</p>}
                </> : <>
                    <p data-no-i18n>Thank you for being part of EndSol! Wishing you a wonderful holiday season.</p>
                    <p>{t("The default calibrations have changed. If you use a standard 1920×1080 display at 100% scaling, I recommend reapplying the preset for your Roblox window mode.")}</p>
                    <p>{t("On Windows 11 with a 48 px taskbar, the maximized Roblox client may be 1920×1009 rather than 1920×1017. Choose the Windowed preset matching your client height. Other window sizes may require manual calibration.")}</p>
                    <ol>
                        <li>{t("Macro Calibrations")} <span>→</span> {t("Built-in calibration presets")}</li>
                        <li>1920×1080 <span>·</span> 100% <span>·</span> {t("Windowed")} / {t("Fullscreen")}</li>
                        <li>{t("Preview preset")} <span>→</span> {t("Apply calibration")}</li>
                    </ol>
                    <p>{t("Your saved points won’t change automatically.")}</p>
                    <div className="developer-notice-links">
                        <a href={COMMUNITY_URL} target="_blank" rel="noreferrer">{t("EndSol Discord")}</a>
                        <a href={ROBLOX_PROFILE} target="_blank" rel="noreferrer">{t("Send Robux")}</a>
                    </div>
                </>}
            </div>
            <div className="developer-notice-actions" key={confirming ? "confirmation" : "notice"}>
                {confirming ? <>
                    <button className="btn" type="button" disabled={saving} onClick={() => showConfirmation(false)}>
                        {t("Cancel")}
                    </button>
                    <button className="btn btn-accent" type="button" disabled={saving} onClick={dismiss}>
                        {t("Close")}
                    </button>
                </> : <>
                    <button className="btn developer-notice-skip" type="button" onClick={() => dialog.current?.close()}>
                        {t("Skip this time")}
                    </button>
                    <button className="btn btn-accent" type="button" onClick={() => showConfirmation(true)}>
                        {t("Close and don’t show again")}
                    </button>
                </>}
            </div>
        </dialog>
    );
}
