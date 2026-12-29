import { useEffect, useState, useRef } from "react";
import { useT } from "../i18n";
import { useConfig } from "../contexts/ConfigContext";
import { BIOME_SELECTOR_VISIBLE } from "../data/biomeSelector";
import { isLinuxDesktop, openPanelSetting } from "../utils/desktop";
import SessionJournal from "./SessionJournal";
import "./StatusPage.css";

type Status = { modules: Record<string, { active: boolean; enabled: boolean }>; incompatibilities: string[]; spot_status?: string; rejoin_in_seconds?: number | null; rejoin_waiting?: boolean; rejoin_player_verified?: boolean; offline_waiting?: boolean };
type Network = { online: boolean; latency_ms?: number; tcp_ms?: number; host?: string; checked_at?: number };
type Diagnostics = {
    roblox?: { processes?: { pid: number }[]; window_found?: boolean; client_rect?: number[] };
    logs?: { latest?: { name?: string; modified?: string } };
    calibration?: { reference_rect?: number[] };
};
type Multi = { enabled?: boolean; main_pid?: number; window_count?: number; last_action?: { status?: string } };
type Bridge = {
    get_active_modules?(): Promise<Status>;
    get_multi_instance_state?(): Promise<Multi>;
    get_network_status?(force: boolean): Promise<Network>;
    get_runtime_diagnostics?(): Promise<Diagnostics>;
};
const bridge = () => window.pywebview?.api as Bridge | undefined;
const readNetwork = (force: boolean) => bridge()?.get_network_status?.(force);
const readStatus = () => bridge()?.get_active_modules?.();
const readSystem = () => bridge()?.get_runtime_diagnostics?.();
const readWindows = () => bridge()?.get_multi_instance_state?.();

// Only take a process and log snapshot when the user asks for it.
function useProbe<T>(active: boolean, period: number, read: (force: boolean) => Promise<T> | undefined) {
    const [data, setData] = useState<T | null>(null);
    const [busy, setBusy] = useState(false);
    const [failed, setFailed] = useState(false);
    const refresh = useRef<() => void>(() => {});
    useEffect(() => {
        if (!active) return;
        let current = true;
        let pending = false;
        const fetch = async (force = false) => {
            if (document.hidden || !current || pending) return;
            pending = true;
            setBusy(true);
            try {
                const value = await read(force);
                if (current) {
                    setData(value ?? null);
                    setFailed(value == null);
                }
            } catch {
                if (current) setFailed(true);
            } finally {
                if (current) setBusy(false);
                pending = false;
            }
        };
        const poll = () => void fetch();
        refresh.current = () => void fetch(true);
        poll();
        const timer = period ? window.setInterval(poll, period) : undefined;
        document.addEventListener("visibilitychange", poll);
        return () => {
            current = false;
            refresh.current = () => {};
            if (timer !== undefined) window.clearInterval(timer);
            document.removeEventListener("visibilitychange", poll);
        };
    }, [active, period, read]);
    return { data, busy, failed, refresh: () => refresh.current() };
}

const windowsOnly = new Set(["Multi-Instances Mode", "Secondary Anti-AFK", "Instance Alerts", "Main Window Pin",
    "Aura Recording", "Rare Biome Recording"]);
const filters = { all: "All", active: "Active", waiting: "Waiting", off: "Off" };
type Filter = keyof typeof filters;
function moduleState(state: Status["modules"][string]) {
    return state.active ? "active" : state.enabled ? "waiting" : "off";
}
function setting(message: string): [string, string?] | null {
    if (message.includes("private server link")) return ["webhook", "private-server-link"];
    if (message.includes("Idle Mode")) return ["otherfeatures", "idle-mode"];
    if (message.includes("Jake Craft")) return ["jakecraft"];
    if (message.includes("Fishing")) return ["fishing"];
    if (!isLinuxDesktop && message.startsWith("Multiple-Instances")) return ["multiinstances"];
    return null;
}
const ms = (value?: number) => typeof value === "number" ? Math.round(value) + " ms" : "—";

export default function StatusPage({ active = true }: { active?: boolean } = {}) {
    const t = useT();
    const { config, isMacroRunning } = useConfig();
    const [systemOpen, setSystemOpen] = useState(false);
    const [moduleFilter, setModuleFilter] = useState<Filter>("all");
    const [query, setQuery] = useState("");
    const [logLines, setLogLines] = useState<string[]>([]);
    const [playerLogMessage, setPlayerLogMessage] = useState("");
    const [logOpenFailed, setLogOpenFailed] = useState(false);
    const [logReadFailed, setLogReadFailed] = useState(false);
    const [autoScroll, setAutoScroll] = useState(true);
    const logContainerRef = useRef<HTMLDivElement>(null);
    const overview = useProbe(active, 2500, readStatus);
    const connection = useProbe(active, 15000, readNetwork);
    const system = useProbe(active && systemOpen, 0, readSystem);
    const windows = useProbe(active && systemOpen && !isLinuxDesktop && !!config?.multiple_instances_enabled, 0, readWindows);

    const network = connection.data;
    const diagnostics = system.data;
    const multi = windows.data;

    useEffect(() => {
        if (!active) return;
        let current = true;
        let pending = false;
        const fetchLogs = async () => {
            const api = window.pywebview?.api;
            if (document.hidden || !current || pending || !api?.get_macro_logs) return;
            pending = true;
            try {
                const { lines } = await api.get_macro_logs();
                if (current && !document.hidden && Array.isArray(lines)) {
                    setLogReadFailed(false);
                    const tail = lines.slice(-50);
                    setLogLines(prev => prev.length === tail.length && prev.every((v, i) => v === tail[i]) ? prev : tail);
                }
            } catch {
                if (current) setLogReadFailed(true);
            } finally {
                pending = false;
            }
        };
        void fetchLogs();
        const timer = window.setInterval(fetchLogs, 3000);
        document.addEventListener("visibilitychange", fetchLogs);
        return () => {
            current = false;
            window.clearInterval(timer);
            document.removeEventListener("visibilitychange", fetchLogs);
        };
    }, [active]);

    const openPlayerLog = async () => {
        try {
            const result = await window.pywebview?.api?.open_current_roblox_log?.();
            setPlayerLogMessage(result?.success ? "" : result?.unavailable
                ? "No current Roblox log could be verified. Open the selected Roblox client and try again."
                : "Could not open the Roblox log.");
        } catch {
            setPlayerLogMessage("Could not open the Roblox log.");
        }
    };

    const openLog = async () => {
        try {
            setLogOpenFailed(!(await window.pywebview?.api?.open_macro_log?.())?.success);
        } catch {
            setLogOpenFailed(true);
        }
    };

    useEffect(() => {
        if (active && autoScroll && logContainerRef.current) {
            logContainerRef.current.scrollTop = logContainerRef.current.scrollHeight;
        }
    }, [active, logLines, autoScroll]);

    const handleLogScroll = () => {
        const el = logContainerRef.current;
        if (!el) return;
        const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
        setAutoScroll(nearBottom);
    };

    const modules = overview.data?.modules ?? {};
    const entries = Object.entries(modules).filter(([name]) => (BIOME_SELECTOR_VISIBLE || name !== "Biome Selector") && (!isLinuxDesktop || !windowsOnly.has(name)));
    const issues = (overview.data?.incompatibilities ?? []).filter(message =>
        !isLinuxDesktop || !/^(Multiple-Instances|Secondary windows)/.test(message));
    const offline = overview.data?.offline_waiting;
    const waiting = overview.data?.rejoin_waiting;
    const playerVerified = waiting && overview.data?.rejoin_player_verified;
    const state = offline ? "Waiting for network" : playerVerified ? "Waiting for game entry" : waiting ? "Waiting for Roblox" :
        modules["Fish in place"]?.active ? "Fish in place" :
        modules["Macro Idle Mode"]?.active ? "Idle Mode" :
        (modules["Biome Detection"]?.active ?? isMacroRunning) ? "Running" : "Stopped";
    const remaining = overview.data?.rejoin_in_seconds;
    const term = query.trim().toLowerCase();
    const matching = entries.filter(([name, value]) => (moduleFilter === "all" || moduleState(value) === moduleFilter)
        && (!term || name.toLowerCase().includes(term) || t(name).toLowerCase().includes(term)));
    const online = !connection.failed && network?.online;
    const networkText = connection.failed ? "Unavailable" : network ? network.online ? "Online" : "Offline" : "Checking…";
    const rect = (r?: number[]) => Array.isArray(r) ? r.join(", ") : "—";

    return (
        <main className="session-view">
            <div className="page-header">
                <h2>{t("Macro Status")}</h2>
            </div>
            <div className="card session-strip">
                <div>
                    <span>{t("Macro")}</span>
                    <strong data-state={state === "Stopped" ? "off" : offline || waiting || state === "Idle Mode" ? "waiting" : "active"}>{t(state)}</strong>
                </div>
                <div>
                    <span>{t("Connection")}</span>
                    <strong data-state={online ? "active" : !connection.failed && network ? "error" : "off"}>{t(networkText)}</strong>
                </div>
                <div>
                    <span>{t("Active / enabled")}</span>
                    <strong>{overview.data && !overview.failed
                        ? entries.filter(([,v]) => v.active).length + " / " + entries.filter(([,v]) => v.enabled || v.active).length
                        : "—"}</strong>
                </div>
                <button type="button" className="btn btn-secondary" disabled={connection.busy}
                    onClick={connection.refresh}>{t(connection.busy ? "Checking…" : "Check now")}</button>
            </div>

            {!overview.failed && offline && <div className="session-note" role="status">
                <div>{t("The macro is paused. EndSol checks the connection automatically and resumes once you’re back in the game. Stop cancels the wait.")}</div>
            </div>}
            {!overview.failed && overview.data?.rejoin_waiting && <div className="session-note" role="status">
                <div>{playerVerified
                    ? t("Roblox opened on the selected account. EndSol will resume when the game loads. Stop cancels the wait.")
                    : t("Waiting for the selected Roblox account to enter the game. Check the account in Roblox or press Stop to cancel.")}</div>
            </div>}
            {!overview.failed && !overview.data?.rejoin_waiting && typeof remaining === "number" && <div className="session-rejoin">
                <span>{t("Scheduled Rejoin")}</span>
                <strong>{remaining <= 0 ? t("Waiting for a safe moment") :
                    [Math.floor(remaining / 3600), Math.floor(remaining / 60) % 60, Math.floor(remaining) % 60]
                        .map(part => String(part).padStart(2, "0")).join(":")}</strong>
                <button className="btn btn-secondary" type="button" onClick={() => openPanelSetting("otherfeatures", "scheduled-rejoin")}>
                    {t("Schedule")}
                </button>
            </div>}
            {!overview.failed && overview.data?.spot_status && <div className="session-note">
                <div><span>{t(overview.data.spot_status)}</span>
                    <button className="btn btn-secondary" type="button" onClick={() => openPanelSetting("fishing")}>{t("Settings")}</button>
                </div>
            </div>}
            {overview.failed && <p className="session-note" role="status">{t("Module status is unavailable. Retrying…")}</p>}
            {issues.length > 0 && <div className="session-note session-issues">
                {issues.map(message => {
                    const destination = setting(message);
                    return <div key={message}>
                        <span>{t(message)}</span>
                        {destination && <button className="btn btn-secondary" type="button"
                            onClick={() => openPanelSetting(...destination)}>{t("Settings")}</button>}
                    </div>;
                })}
            </div>}

            <section className="card">
                <div className="session-heading">
                    <div><h3>{t("Macro Session Log")}</h3><span>{t("Last 50 lines")}</span></div>
                    {!autoScroll && <button className="btn btn-secondary" type="button"
                        onClick={() => setAutoScroll(true)}>{t("Jump to latest")}</button>}
                    {window.pywebview?.api?.open_macro_log && (
                        <button className="btn" type="button" onClick={openLog}>{t("Open log file")}</button>
                    )}
                </div>
                {logOpenFailed && <p className="session-error" role="status">{t("Could not open the current session log.")}</p>}
                {logReadFailed && <p className="session-error" role="status">{t("Could not refresh the log. Retrying…")}</p>}
                <div className="session-log" ref={logContainerRef} tabIndex={0} onScroll={handleLogScroll}
                    role="region" aria-label={t("Macro Session Log")} data-no-i18n>
                    {!logLines.length && <span>{t("No log entries yet.")}</span>}
                    {logLines.map((line, i) => <div key={i}
                        data-level={/\b(error|failed|exception)\b/i.test(line) ? "error"
                            : /\bwarn(ing)?\b/i.test(line) ? "warning"
                            : /\[(aura|biome|fishing)\]/i.test(line) ? "event" : undefined}>{line}</div>)}
                </div>
            </section>

            {!isLinuxDesktop && !!window.pywebview?.api?.get_macro_journal && <SessionJournal />}


            <details className="card session-fold">
                <summary>{t("Modules")} <span>{entries.length}</span></summary>
                <div className="session-filters">
                    {(Object.keys(filters) as Filter[]).map(key =>
                        <button type="button" key={key} className="btn btn-secondary" aria-pressed={key === moduleFilter}
                            onClick={() => setModuleFilter(key)}>{t(filters[key])}</button>)}
                    <input type="search" className="form-input" placeholder={t("Find a module")}
                        aria-label={t("Find a module")} value={query} onChange={event => setQuery(event.target.value)} />
                </div>
                <div className="session-modules">
                    {matching.map(([name,value]) => <div key={name}>
                        <span>{t(name)}</span>
                        <strong data-state={moduleState(value)}>{t(filters[moduleState(value)])}</strong>
                    </div>)}
                </div>
                {overview.data && !matching.length && <p>{t("No matching modules.")}</p>}
            </details>

            <details className="card session-fold" onToggle={event => setSystemOpen(event.currentTarget.open)}>
                <summary>{t("System details")}</summary>
                {systemOpen && <>
                    <div className="session-heading">
                        <span>{t("Refresh to check the current window and log file.")}</span>
                        <button className="btn btn-secondary" type="button" disabled={system.busy || windows.busy}
                            onClick={() => { system.refresh(); windows.refresh(); connection.refresh(); }}>
                            {t(system.busy ? "Checking…" : "Refresh")}</button>
                    </div>
                    {!isLinuxDesktop && window.pywebview?.api?.open_current_roblox_log &&
                        <button className="btn" type="button" onClick={openPlayerLog}>{t("Open current Roblox log")}</button>}
                    {playerLogMessage && <p className="session-error" role="status">{t(playerLogMessage)}</p>}
                    {system.failed && <p className="session-error" role="status">{t("Could not read system details.")}</p>}
                    <dl className="session-readout">
                        <dt>{t("Network check")}</dt><dd>{network?.host || "—"} · {network?.checked_at
                            ? new Date(network.checked_at * 1000).toLocaleTimeString() : "—"}</dd>
                        <dt>Web/API · TCP</dt><dd>{online ? ms(network?.latency_ms) + " · " + ms(network?.tcp_ms) : "—"}</dd>
                        {diagnostics && !system.failed && <>
                            <dt>{t("Roblox window")}</dt><dd>{diagnostics.roblox?.window_found
                                ? rect(diagnostics.roblox.client_rect) : t("Not found")}</dd>
                            <dt>{t("Roblox processes")}</dt><dd>{diagnostics.roblox?.processes?.map(p => p.pid).join(", ") || "—"}</dd>
                            <dt>{t("Saved calibration area")}</dt><dd>{rect(diagnostics.calibration?.reference_rect)}</dd>
                            <dt>{t("Latest Roblox log")}</dt><dd data-no-i18n>{diagnostics.logs?.latest?.name || "—"}</dd>

                        </>}
                        {!isLinuxDesktop && multi?.enabled && !windows.failed && config?.multiple_instances_enabled && <>
                            <dt>{t("Main window")}</dt><dd>PID {multi.main_pid ?? "—"}</dd>
                            <dt>{t("Background windows")}</dt><dd>{Math.max(0, (multi.window_count || 0) - 1)}</dd>
                            <dt>{t("Last action")}</dt><dd>{multi.last_action?.status || "—"}</dd>
                        </>}
                    </dl>
                    <button className="btn btn-secondary" type="button"
                        onClick={() => openPanelSetting("otherfeatures", "detailed-logs")}>{t("Detailed logs")}</button>
                </>}
            </details>
        </main>
    );
}
