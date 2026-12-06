import { useEffect, useRef, useState } from "react";
import { COMMUNITY_URL, ROBLOX_PROFILE } from "../data/projectLinks";
import { useT } from "../i18n";

export default function DeveloperNotice() {
    const t = useT();
    const dialog = useRef<HTMLDialogElement>(null);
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

    const dismiss = async () => {
        if (saving) return;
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
            onCancel={e => e.preventDefault()}
        >
            <h2 id="developer-notice-title" tabIndex={-1}>{t("A note from the developer")}</h2>
            <p>{t("I’m still working on EndSol Macro and adding features. We now have an EndSol Discord where you can follow updates and report bugs directly to me. I read the reports there and use them to work on fixes.")}</p>
            <p>{t("I maintain EndSol Macro on my own. If you’d like to support my work, you can send Robux through my Roblox profile.")}</p>
            <div className="developer-notice-links">
                <a className="btn" href={COMMUNITY_URL} target="_blank" rel="noreferrer">{t("EndSol Discord")}</a>
                <a className="btn" href={ROBLOX_PROFILE} target="_blank" rel="noreferrer">{t("Send Robux")}</a>
            </div>
            <p>{t("Thanks for using EndSol Macro and helping me improve it!")}</p>
            {saveFailed && <p role="alert">{t("Could not save your choice. Please try again.")}</p>}
            <div className="developer-notice-actions">
                <button className="developer-notice-skip" type="button" disabled={saving} onClick={() => dialog.current?.close()}>
                    {t("Skip this time")}
                </button>
                <button className="btn btn-accent" type="button" disabled={saving} onClick={dismiss}>
                    {t("Close message")}
                </button>
            </div>
        </dialog>
    );
}
