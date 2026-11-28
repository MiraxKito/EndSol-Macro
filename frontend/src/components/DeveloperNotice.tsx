import { useEffect, useRef, useState } from "react";
import { BOOSTY_URL, ISSUES_URL, ROBLOX_PROFILE } from "../data/projectLinks";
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
            <p>{t("I’m still updating EndSol Macro and adding new features. If you find a bug or something doesn’t work as expected, please report it on GitHub. I’ll look into it and work on a fix. Reports in the official Sol’s RNG Discord are easy for me to miss.")}</p>
            <p>{t("I work on EndSol Macro on my own, and updates and bug fixes take time and patience. If you’d like to support my work, you can donate on Boosty or send Robux through my Roblox profile.")}</p>
            <div className="developer-notice-links">
                <a className="btn" href={ISSUES_URL} target="_blank" rel="noreferrer">{t("GitHub Issues")}</a>
                <a className="btn" href={BOOSTY_URL} target="_blank" rel="noreferrer">{t("Support on Boosty")}</a>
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
