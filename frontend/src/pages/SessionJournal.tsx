import { useState } from "react";
import { useT } from "../i18n";

const modules = {
    "": "All modules", session: "Macro", reconnect: "Reconnect", biome_aura: "Biomes and auras",
    fishing: "Fishing", merchant: "Merchants", discord: "Discord", accounts: "Accounts", other: "Other",
};
const levels = { "": "All levels", info: "Info", warning: "Warning", error: "Error" };
type Cursor = [string, number];
type Row = { text: string; level: string; attempt: string | null; run: string | null };
type Preview = { token: string; system: Record<string, unknown>; log: string[] };

export default function SessionJournal() {
    const t = useT();
    const api = window.pywebview?.api;
    const [query, setQuery] = useState("");
    const [module, setModule] = useState("");
    const [level, setLevel] = useState("");
    const [loaded, setLoaded] = useState(false);
    const [search, setSearch] = useState({ query: "", module: "", level: "" });
    const [rows, setRows] = useState<Row[]>([]);
    const [cursor, setCursor] = useState<Cursor | null>(null);
    const [busy, setBusy] = useState(false);
    const [message, setMessage] = useState("");
    const [preview, setPreview] = useState<Preview | null>(null);
    const nativeReport = !!api?.preview_support_report && !new URLSearchParams(window.location?.search).has("safe_mode");

    const read = async (position: Cursor | null, filters: typeof search) => {
        if (busy) return;
        setBusy(true);
        setMessage("");
        try {
            const page = await api?.get_macro_journal?.(position, filters.query, filters.module, filters.level);
            if (page?.reset) {
                setCursor(null);
                setMessage("Session logs have rotated. Refresh the journal.");
            } else if (page?.rows) {
                const next = page.rows;
                setRows(old => position ? [...old, ...next] : next);
                setCursor(page.cursor ?? null);
                setSearch(filters);
                setLoaded(true);
            } else setMessage(page?.error || "Could not read the session log.");
        } catch {
            setMessage("Could not read the session log.");
        } finally {
            setBusy(false);
        }
    };

    const showPreview = async () => {
        setBusy(true);
        setMessage("");
        setPreview(null);
        try {
            const report = await api?.preview_support_report?.();
            if (report?.token && report.system && report.log) {
                setPreview({ token: report.token, system: report.system, log: report.log });
            } else setMessage(report?.error || "Could not prepare the support report.");
        } catch {
            setMessage("Could not prepare the support report.");
        } finally {
            setBusy(false);
        }
    };

    const save = async (token: string) => {
        setBusy(true);
        setMessage("");
        try {
            const result = await api?.save_support_report?.(token);
            if (result?.success) setMessage("Support report saved.");
            else if (!result?.cancelled) setMessage(result?.error || "Could not save the support report.");
        } catch {
            setMessage("Could not save the support report.");
        } finally {
            setBusy(false);
        }
    };

    const copy = async () => {
        try {
            await navigator.clipboard.writeText(rows.map(row => row.text).join("\n"));
            setMessage("Journal entries copied.");
        } catch {
            setMessage("Could not copy the journal entries.");
        }
    };

    return <details className="card session-fold" onToggle={event => {
        if (event.currentTarget.open && !loaded) void read(null, search);
    }}>
        <summary>{t("Journal history")}</summary>
        <form className="session-filters" onSubmit={event => { event.preventDefault(); void read(null, { query, module, level }); }}>
            <input className="form-input" aria-label={t("Search the journal")} placeholder={t("Search the journal")}
                type="search" maxLength={160} value={query} onChange={event => setQuery(event.target.value)} />
            <select className="form-input" aria-label={t("Module")} value={module} onChange={event => setModule(event.target.value)}>
                {Object.entries(modules).map(([key, label]) => <option key={key} value={key}>{t(label)}</option>)}
            </select>
            <select className="form-input" aria-label={t("Level")} value={level} onChange={event => setLevel(event.target.value)}>
                {Object.entries(levels).map(([key, label]) => <option key={key} value={key}>{t(label)}</option>)}
            </select>
            <button type="submit" className="btn btn-secondary" disabled={busy}>{t("Search")}</button>
        </form>
        {message && <p role="status">{t(message)}</p>}
        <div className="session-log" aria-label={t("Journal history")} role="region" tabIndex={0} data-no-i18n>
            {!rows.length && <span>{t(busy ? "Loading…" : "No matching log entries.")}</span>}
            {rows.map((row, i) => <div key={i} data-level={row.level}>
                {row.text}{(row.attempt || row.run) && <button className="btn btn-secondary journal-attempt" type="button"
                    disabled={busy} onClick={() => {
                        const id = row.attempt || row.run || "";
                        const category = row.attempt ? "reconnect" : "session";
                        setQuery(id);
                        setModule(category);
                        setLevel("");
                        void read(null, { query: id, module: category, level: "" });
                    }}>{t(row.attempt ? "Show reconnect attempt" : "Show run markers")}</button>}
            </div>)}
        </div>
        <div className="session-filters">
            {cursor && <button className="btn btn-secondary" type="button" disabled={busy}
                onClick={() => void read(cursor, search)}>{t("Load older entries")}</button>}
            <button className="btn btn-secondary" type="button" disabled={!rows.length || busy}
                onClick={() => void copy()}>{t("Copy entries")}</button>
            {nativeReport && <button className="btn btn-secondary" type="button" disabled={busy}
                onClick={() => void showPreview()}>{t("Preview support report")}</button>}
        </div>
        {preview && <section aria-label={t("Support report")}
            className="journal-report">
            <h4>{t("Support report")}</h4>
            <p>{t("Review the system details and log entries that will be saved in the ZIP file.")}</p>
            <pre className="session-log" data-no-i18n>{JSON.stringify(preview.system, null, 2)}{"\n\n"}{preview.log.join("\n")}</pre>
            <div className="session-filters">
                <button className="btn btn-accent" type="button" disabled={busy}
                    onClick={() => void save(preview.token)}>{t("Save report ZIP")}</button>
                <button className="btn btn-secondary" type="button" disabled={busy}
                    onClick={() => setPreview(null)}>{t("Close preview")}</button>
            </div>
        </section>}
    </details>;
}
