import { useCallback, useEffect, useRef, useState } from "react";
import { useConfig } from "../contexts/ConfigContext";
import { useT } from "../i18n";
import ToggleSwitch from "../components/ToggleSwitch";
import { isDiscordWebhookUrl, moveWebhookJoinRestriction, updateWebhookJoinRestriction } from "../utils/webhookGuard";
import AccountActivity from "./AccountActivity";
import ProfileEditor from "./ProfileEditor";
import "./MultiInstancePage.css";

type AlertProfile = Partial<{ multi_instance_alert_rare_biomes_only: boolean; multi_instance_aura_min_rarity: number; enable_aura_detection: boolean }>;
type OpenProfile = { saved?: boolean; is_main?: boolean; missing?: boolean; alert_overrides?: AlertProfile; alert_effective?: AlertProfile; user_id: string; username: string; fishing: boolean; craft: boolean; extra?:Record<string,boolean>; cadence?:Record<string,number>; options?:Record<string,string|boolean>; route:boolean; totals?:{fishing:number;craft:number}; calibrated: boolean; selected: boolean; status?: {state?: string; fishing_count?: number; craft_count?: number} };
const profileTaskGroups: { title: string; tasks: [string, string][] }[] = [
  { title: "Fishing & crafting", tasks: [
    ["fishing", "Fishing"], ["sales", "Fishing sales"], ["craft", "Jake Craft"], ["stella", "Stella crafting"],
  ] },
  { title: "Merchants & items", tasks: [
    ["merchant", "Merchant Teleporter"], ["merchant_chat", "Merchant chat detection"], ["items", "Configured consumables"],
  ] },
  { title: "Quests & minigames", tasks: [
    ["quests", "Claim daily quests"], ["board", "Quest Board"], ["checkin", "Daily Check-In"], ["memory", "Memory Match"], ["obby", "Basic Obby"],
  ] },
  { title: "Eden", tasks: [
    ["eden_scan", "Eden chat detection"], ["eden_walk", "Walk to Eden spawn"], ["eden_contract", "Eden contract"],
  ] },
  { title: "General actions", tasks: [
    ["autoroll", "Auto-Roll In Biome"], ["biomes", "Configured biome actions"], ["chat_close", "Auto Chat Close"], ["paths", "Scheduled custom paths"], ["route", "Walk to the activity if missing"],
  ] },
];
function profileTaskEnabled(profile: OpenProfile, task: string): boolean {
  if (task === "fishing" || task === "craft" || task === "route") return profile[task];
  return profile.extra?.[task] === true;
}
type RobloxWindow = { hwnd: number; pid: number; title: string; rect?: number[]; visible: boolean };
type InstanceInfo = {
  pid: number;
  title: string;
  username?: string | null;
  main?: boolean;
  log_mapped?: boolean;
  exe?: string | null;
  biome?: string | null;
  aura?: string | null;
  last_event?: string | null;
};
type MultiState = {
  enabled: boolean;
  provider: string;
  windows: RobloxWindow[];
  window_count: number;
  main_pid?: number | null;
  last_action?: { status?: string; reason?: string; pid?: number; at?: number } | null;
  statistics_enabled: boolean;
  capabilities: Record<string, boolean>;
  warning?: string;
  alerts_enabled?: boolean;
  instances?: InstanceInfo[];
};
type LauncherAccount = { username: string; userid: string; added_at?: string; own_server?: boolean };
type LauncherState = {
  success?: boolean;
  accounts?: LauncherAccount[];
  mutex_held?: boolean;
  mutex_note?: string;
  cookie_lock_held?: boolean;
  cookie_lock_note?: string;
  login_active?: boolean;
  login_status?: string;
  login_username?: string;
  last_error?: string;
  last_launched?: string;
  running_accounts?: string[];
};

const initial: MultiState = { enabled: false, provider: "EndSol built-in", windows: [], window_count: 0, statistics_enabled: true, capabilities: {} };

export default function MultiInstancePage({ active = true }: { active?: boolean } = {}) {
  const { config, saveConfig, refreshConfig, isMacroRunning } = useConfig();
  const t = useT();
  const [state, setState] = useState<MultiState>(initial);
  const profilesMode = config?.multi_instance_mode === "open_profiles";
  const [profiles, setProfiles] = useState<OpenProfile[]>([]);
  const [editingProfile, setEditingProfile] = useState<OpenProfile | null>(null);
  const [launcher, setLauncher] = useState<LauncherState>({});
  const [launcherStatus, setLauncherStatus] = useState<"loading" | "ready" | "error">("loading");
  const [message, setMessage] = useState("");
  const [removingAccount, setRemovingAccount] = useState<string | null>(null);
  const [removalPending, setRemovalPending] = useState(false);
  const removing = useRef(false);
  const [startingLogin, setStartingLogin] = useState(false);
  // a Launch click disables THAT account's button immediately; it stays
  // disabled until the poll reports the account as running (button turns
  // into an accent "Running") or for at most 60 s (click lost / launch
  // refused -> the button becomes clickable again).
  const [launchingAt, setLaunchingAt] = useState<Record<string, number>>({});
  // a Close click disables THAT window's button until the poll stops
  // reporting the PID (or for at most 20 s if the close was refused).
  const [closingAt, setClosingAt] = useState<Record<number, number>>({});
  const api = window.pywebview?.api;
  const request = useRef(0);
  const refresh = useCallback(async () => {
    const id = ++request.current;
    const loadLauncher = async () => {
      try {
        const current = await api?.launcher_get_state?.();
        if (id !== request.current) return;
        if (!current || current.success === false || !Array.isArray(current.accounts)) {
          setLauncherStatus("error");
          return;
        }
        setLauncher(current as LauncherState);
        setLauncherStatus("ready");
      } catch {
        if (id === request.current) setLauncherStatus("error");
      }
    };
    const loadWindows = async () => {
      try {
        const current = await api?.get_multi_instance_state?.();
        if (id === request.current && current) setState(current as MultiState);
      } catch (error) {
        if (id === request.current) setMessage(String(error));
      }
    };
    const loadProfiles = async () => {
      try {
        const res = await api?.open_profiles_view?.();
        if (id === request.current && res && res.success !== false) setProfiles(res.profiles || []);
      } catch { /* Keep the last successfully loaded profiles. */ }
    };
    await Promise.all([loadLauncher(), loadWindows(), loadProfiles()]);
  }, [api]);
  useEffect(() => {
    if (!active) return;
    let pending = false;
    const poll = async () => {
      if (pending || document.hidden) return;
      pending = true;
      try { await refresh(); } finally { pending = false; }
    };
    void poll();
    const timer = window.setInterval(poll, 2000);
    document.addEventListener("visibilitychange", poll);
    return () => {
      request.current++;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", poll);
    };
  }, [active, refresh]);
  const toggle = async (enabled: boolean) => {
    try {
      if (!api?.set_multi_instance_enabled) { setMessage(t("API bridge is not ready yet — wait a second and try again.")); return; }
      const result = await api.set_multi_instance_enabled(enabled, profilesMode ? "open_profiles" : "main_background");
      if (!result?.success) { setMessage(result?.error || t("Failed to toggle mode.")); return; }
      setState((prev) => ({ ...prev, enabled }));
      await refreshConfig();
      setMessage(enabled ? t(profilesMode ? "Open window profiles" : "Mode enabled. The full detector runs on the main window; secondary windows get Anti-AFK and alerts while the macro is active.") : t("Mode disabled. Normal single-window macro is available again."));
      await refresh();
    } catch (error) {
      setMessage(t("Toggle failed") + ": " + String(error));
    }
  };
  const setMain = async (pid: number) => {
    try {
      if (!api?.set_multi_instance_main) { setMessage(t("API bridge is not ready yet — wait a second and try again.")); return; }
      const result = await api.set_multi_instance_main(pid);
      if (!result?.success) { setMessage(t(result?.error || "Failed to set the main window.")); return; }
      await refreshConfig();
      setMessage(pid ? t("Main window set to PID") + " " + pid + "." : t("Main window set to automatic."));
      await refresh();
    } catch (error) {
      setMessage(t("Failed to set the main window") + ": " + String(error));
    }
  };
  const startLogin = async () => {
    setStartingLogin(true);
    try {
      const res = await api?.launcher_start_login?.();
      if (!res?.success) setMessage(t(res?.error || "Could not start account setup."));
      else { setMessage(""); await refresh(); }
    } catch (error) { setMessage(String(error)); }
    finally { setStartingLogin(false); }
  };
  const cancelLogin = async () => {
    try { await api?.launcher_cancel_login?.(); await refresh(); } catch (error) { setMessage(String(error)); }
  };
  const launchAccount = async (username: string) => {
    setLaunchingAt((prev) => ({ ...prev, [username]: Date.now() }));
    try {
      const res = await api?.launcher_launch_account?.(username);
      if (!res?.success) {
        setMessage(res?.error || t("Launch failed."));
        setLaunchingAt((prev) => { const next = { ...prev }; delete next[username]; return next; });
      } else {
        setMessage(t("Launched") + " @" + username + ". " + t("The client logs into its own account automatically."));
      }
      await refresh();
    } catch (error) {
      setMessage(String(error));
      setLaunchingAt((prev) => { const next = { ...prev }; delete next[username]; return next; });
    }
  };
  const removeAccount = async (username: string) => {
    if (removing.current || removingAccount !== username) return;
    removing.current = true;
    setRemovalPending(true);
    try {
      const res = await api?.launcher_remove_account?.(username);
      if (!res?.success) setMessage(res?.error || t("Failed to remove the account."));
      else setRemovingAccount(null);
      await refresh();
    } catch (error) { setMessage(String(error)); }
    finally { removing.current = false; setRemovalPending(false); }
  };
  const closeInstance = async (pid: number) => {
    setClosingAt((prev) => ({ ...prev, [pid]: Date.now() }));
    try {
      if (!api?.close_multi_instance) { setMessage(t("API bridge is not ready yet — wait a second and try again.")); setClosingAt((prev) => { const next = { ...prev }; delete next[pid]; return next; }); return; }
      const res = await api.close_multi_instance(pid);
      if (!res?.success) {
        setMessage(res?.error || t("Failed to close the instance."));
        setClosingAt((prev) => { const next = { ...prev }; delete next[pid]; return next; });
      } else {
        setMessage(t("Roblox client closed") + " (PID " + pid + (res?.forced ? ", " + t("forced after the grace period") : "") + ").");
      }
      await refresh();
    } catch (error) {
      setMessage(String(error));
      setClosingAt((prev) => { const next = { ...prev }; delete next[pid]; return next; });
    }
  };
  const setOwnServer = async (username: string, enabled: boolean) => {
    try {
      const res = await api?.launcher_set_own_server?.(username, enabled);
      if (!res?.success) setMessage(res?.error || t("Failed to update the account."));
      await refresh();
    } catch (error) { setMessage(String(error)); }
  };
  const time = state.last_action?.at ? new Date(state.last_action.at * 1000).toLocaleTimeString() : "—";
  useEffect(() => {
    if (!active) return;
    const prune = <T extends Record<string, number>>(pending: T, ms: number) => {
      const live = Object.entries(pending).filter(([,at]) => Date.now() - at < ms);
      return live.length === Object.keys(pending).length ? pending : Object.fromEntries(live) as T;
    };
    if (!Object.keys(launchingAt).length && !Object.keys(closingAt).length) return;
    const timer = window.setInterval(() => {
      setLaunchingAt(prev => prune(prev, 60000));
      setClosingAt(prev => prune(prev, 20000));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [active, launchingAt, closingAt]);
  const updateConfig = (key: string, value: unknown) => {
    if (config) void saveConfig({ ...config, [key]: value });
  };
  const dedicatedWebhook = String(config?.multi_instance_webhook_url || "");
  const joinRestrictions: string[] = Array.isArray(config?.webhook_rare_join_only_urls) ? config.webhook_rare_join_only_urls : [];
  const disabledUrls: string[] = Array.isArray(config?.webhook_disabled_urls) ? config.webhook_disabled_urls : [];
  const updateDedicatedWebhook = (url: string) => {
    if (!config) return;
    const mainUrls = Array.isArray(config.webhook_url) ? config.webhook_url.filter(url => typeof url === "string") : [String(config.webhook_url || "")];
    void saveConfig({
      ...config,
      multi_instance_webhook_url: url,
      webhook_rare_join_only_urls: moveWebhookJoinRestriction(joinRestrictions, dedicatedWebhook, url, mainUrls),
      webhook_disabled_urls: moveWebhookJoinRestriction(disabledUrls, dedicatedWebhook, url, mainUrls),
    });
  };
  const instanceFor = (pid: number) => state.instances?.find((i) => i.pid === pid);
  const knownProfileIds = new Set(profiles.filter(p => !p.is_main).map(p => p.user_id));
  const priority: string[] = Array.isArray(config?.open_profile_priority)
    ? (config.open_profile_priority as string[]).filter(id => knownProfileIds.has(id)) : [];
  const accounts = launcher.accounts || [];
  const runningAccounts = new Set(launcher.running_accounts || []);
  const launcherUnavailable = launcherStatus !== "ready";
  const accountSetupActive = startingLogin || launcher.login_active || launcherUnavailable;
  useEffect(() => {
    if (!active || editingProfile) setRemovingAccount(null);
  }, [active, editingProfile]);
  if (editingProfile) return <main className="multi-page">
    <ProfileEditor profile={profiles.find(p => p.user_id === editingProfile.user_id) || editingProfile}
      onClose={() => setEditingProfile(null)} onUpdated={refresh} />
  </main>;
  return <main className="multi-page">
    <div className="page-header">
      <h2>{t("Multiple-Instances")}</h2>
      <p>{t("Launch Roblox accounts and choose which window runs the macro.")}</p>
    </div>
    <section className="card multi-overview">
      <div className="multi-overview-heading">
        <div className="multi-overview-title">
          <div className="multi-mode-icon" aria-hidden="true">
            <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round">
              <rect x="3" y="7" width="14" height="13" rx="2" />
              <path d="M7 7V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-2M3 11h14" />
            </svg>
          </div>
          <div><h3>{t(profilesMode ? "Open window profiles" : "Main + background windows")}</h3>
            <p>{state.window_count} {t("Roblox windows detected")}</p></div>
        </div>
        <span className={`multi-status ${state.enabled ? "is-on" : "is-off"}`}>
          <span className="status-dot" aria-hidden="true" />{state.enabled ? t("Enabled") : t("Disabled")}
        </span>
      </div>
      <div className="alert-config-row"><label><span>{t("Operating mode")}</span>
        <select value={profilesMode ? "open_profiles" : "main_background"} disabled={state.enabled}
          onChange={e => updateConfig("multi_instance_mode", e.target.value)}>
          <option value="main_background">{t("Main + background windows")}</option>
          <option value="open_profiles">{t("Open window profiles")} · {t("Experimental")}</option>
        </select></label></div>
      {profilesMode && <div className="multi-experiment">
        <strong>{t("Experimental")}</strong><span>{t("Open window profiles are currently being tested.")}</span>
      </div>}
      {profilesMode ? <p className="muted">{t("Main keeps its current settings. Up to two extra profiles run their selected tasks. Other windows receive only Anti-AFK. Saved accounts can be relaunched after a disconnect.")}</p> :       <div className="multi-roles">
        <div><strong>{t("Main window")}</strong><span>{t("All macro routines run here.")}</span></div>
        <div><strong>{t("Background windows")}</strong><span>{t("Anti-AFK and optional alerts while the macro runs.")}</span></div>
      </div>}
      <ToggleSwitch label={t("Enable multi-instance mode")} description={t("Allow EndSol to manage more than one Roblox window.")} checked={state.enabled} onChange={toggle} />
      {message && <p className="multi-feedback" role="status">{message}</p>}
    </section>
    <div className="multi-notice"><strong>{t("Important")}</strong><span>{state.warning || t("Saved sessions are encrypted with Windows DPAPI and stay on this PC. EndSol uses them with Roblox authentication.")}</span></div>
    <div className={"multi-grid" + (profilesMode ? " multi-grid-full" : "")}>
      <div className="card">
        <div className="card-header">
          <div className="card-icon">👥</div>
          <div>
            <h3>{t("Accounts")}</h3>
            <p>{t("Close all Roblox Player instances, press Add account, then join a game from the browser already signed into that account.")}</p>
          </div>
        </div>
        {launcherStatus === "error" && <p className="form-hint" role="status">{t("Could not load saved accounts. Retrying...")}</p>}
        {accounts.length ? <div className="window-list">{accounts.map(acc => {
          const isRunning = runningAccounts.has(acc.username);
          const launchTs = launchingAt[acc.username];
          const isLaunching = !!launchTs && Date.now() - launchTs < 60000 && !isRunning;
          const busy = isRunning || isLaunching || accountSetupActive;
          const confirming = removingAccount === acc.username;
          return <div className="window-row" key={acc.username}>
            <span className="window-order">@</span>
            <div><b>{acc.username}</b><small>{acc.added_at ? t("Added") + " " + acc.added_at : ""}{isRunning ? " · " + t("running") : ""}</small></div>
            <div className="account-actions">
              {state.enabled && <>
                <label className="own-server-toggle" title={t("Launch this account into its own private server instead of the Webhook link")}>
                  <input type="checkbox" checked={!!acc.own_server} disabled={launcherUnavailable} onChange={e => void setOwnServer(acc.username, e.target.checked)} />{t("Own Server")}
                </label>
                <button className={"btn" + (isRunning ? " btn-accent" : "")} disabled={busy} title={isRunning ? t("This account already has a running client") : undefined} onClick={() => void launchAccount(acc.username)}>{isRunning ? t("Running") : t("Launch")}</button>
              </>}
              <button type="button" className="account-remove" aria-label={t("Remove the stored session") + " @" + acc.username} aria-expanded={confirming}
                disabled={removalPending || launcherUnavailable} onClick={() => setRemovingAccount(acc.username)} title={t("Remove the stored session")}>×</button>
            </div>
            {confirming && <div className="account-remove-confirm" role="group" aria-label={t("Remove saved account?")}
              onKeyDown={e => { if (e.key === "Escape" && !removalPending) setRemovingAccount(null); }}>
              <strong>{t("Remove saved account?")} @{acc.username}</strong>
              <p>{t("The saved login will be removed. Your Roblox account and macro profile will remain.")}</p>
              <div className="account-remove-buttons">
                <button type="button" className="btn btn-secondary" autoFocus disabled={removalPending} onClick={() => setRemovingAccount(null)}>{t("Cancel")}</button>
                <button type="button" className="btn btn-stop" disabled={removalPending || launcherUnavailable} onClick={() => void removeAccount(acc.username)}>{t("Remove account")}</button>
              </div>
            </div>}
          </div>;
        })}</div> : launcherStatus === "ready" ? <div className="empty-state">{t("No accounts stored yet - add one below.")}</div> : launcherStatus === "loading" ? <div className="empty-state">{t("Loading...")}</div> : null}
        <div className="alert-config-row" style={{ alignItems: "center" }}>
          {launcher.login_active
            ? <><span className="form-hint" style={{ margin: 0 }}>{t(launcher.login_status || "Waiting for Roblox Player. Launch from your signed-in browser and join a game.")}</span><button className="btn btn-secondary" onClick={() => void cancelLogin()}>{t("Cancel")}</button></>
            : state.enabled && <button className="btn" disabled={startingLogin || launcherUnavailable} onClick={() => void startLogin()}>{t("Add account")}</button>}
        </div>
        {launcher.login_status && !launcher.login_active && <p className="form-hint">{t(launcher.login_status)}{launcher.login_username ? ` @${launcher.login_username}` : ""}</p>}
        {state.enabled && <p className="muted">{t("Launches join the private server link from the Webhook page. Without it the client opens at the home screen.")}</p>}
        {profilesMode && <p className="muted">{t("With Auto Reconnect enabled, selected saved accounts use Launch with their server settings. Accounts without a saved session wait for you to return them.")}</p>}
        {launcher.last_launched && <p className="form-hint">{t("Last launch")}: {launcher.last_launched}</p>}
      </div>
      {state.enabled && !profilesMode && <div className="card">
        <div className="card-header">
          <div className="card-icon">🔍</div>
          <div>
            <h3>{t("Roblox Windows")}</h3>
            <p>{t("Main window")}</p>
          </div>
        </div>
        <div className="alert-config-row"><label><span>{t("Main window")}</span><select value={Number(config?.multi_instance_main_pid ?? 0)} onChange={(e) => void setMain(Number(e.target.value))}>
          <option value={0}>{t("Auto (window of the configured account)")}</option>
          {state.windows.map((item) => { const inst = instanceFor(item.pid); const uname = inst?.username; return <option key={item.pid} value={item.pid}>{(item.title || "Roblox") + " — PID " + item.pid + (uname ? " (" + uname + ")" : "")}</option>; })}
        </select></label></div>
        <p className="muted multi-current-main">{state.main_pid
          ? t("Resolved main window") + ": " + (instanceFor(state.main_pid)?.username ? "@" + instanceFor(state.main_pid)?.username + " / " : "") + "PID " + state.main_pid
          : t(state.enabled ? "Waiting for a confirmed window and Player log for the configured Roblox account." : "All full macro features run on the main window.")}</p>
        {state.windows.length ? <div className="window-list">{state.windows.map((item, index) => {
          const inst = instanceFor(item.pid);
          const isMain = inst?.main || item.pid === state.main_pid;
          const exe = inst?.exe;
          const unusualExe = exe && !/^(robloxplayerbeta|windows10universal)(\.exe)?$/i.test(exe);
          const isClosing = Date.now() - (closingAt[item.pid] || 0) < 20000;
          return <div className={"window-row" + (isMain ? " is-main" : "")} key={item.hwnd}>
            <span className="window-order" aria-hidden="true">{index + 1}</span>
            <div className="multi-window-info">
              <b>{item.title || "Roblox"}</b>
              <small>PID {item.pid}{inst?.username ? " / @" + inst.username : ""}{unusualExe ? " / " + exe : ""}</small>
              {!isMain && (inst?.biome || inst?.aura || inst?.last_event) && <small className="window-events">
                {[inst.biome && t("Biome") + ": " + inst.biome, inst.aura && t("Aura") + ": " + inst.aura, inst.last_event].filter(Boolean).join(" / ")}
              </small>}
            </div>
            <div className="multi-window-controls">
              <span className="multi-window-role">{isMain ? t("Main") : t("Background")}</span>
              <button className="btn btn-secondary" disabled={isClosing}
                title={t("Close this Roblox window (the client exits like the X button; a hung client is terminated)")}
                onClick={() => void closeInstance(item.pid)}>{isClosing ? t("Closing:") : t("Close")}</button>
            </div>
          </div>;
        })}</div> : <div className="empty-state">{t("No Roblox windows detected. Launch an instance above or start Roblox manually.")}</div>}
      </div>}
    </div>
    {active && !profilesMode && <AccountActivity accounts={accounts} />}
    {(profilesMode || profiles.some(p => p.saved)) && <section className="card profile-panel">
      <div className="card-header">
        <div className="card-icon" aria-hidden="true">@</div>
        <div><h3>{t("Account profiles")}</h3>
          <p>{t("Set up each account separately. Saved profiles stay here when Roblox closes. Your main account uses the regular macro settings.")}</p>
        </div>
      </div>
      <div className="profile-guide">
        <div><b>{t("1. Choose accounts")}</b><span>{t("Give up to two extra accounts priority. At Start, only verified open windows are selected; you can change priority without deleting saved profiles.")}</span></div>
        <div><b>{t("2. Set calibration")}</b><span>{t("Apply a matching preset or copy the main calibration if the windows match.")}</span></div>
        <div><b>{t("3. Choose activities")}</b><span>{t("Select the tasks, then place the character near the chosen activity. Stop the cycle to edit.")}</span></div>
      </div>
      <div className="profile-list-heading">
        <span>{profiles.length} {t("Account profiles")}</span>
        <span>{priority.length}/2 {t("Priority accounts")}</span>
      </div>
      {!profiles.length && <p className="empty-state">{t("No saved profiles or verified windows yet.")}</p>}
      <div className="profile-list">
      {profiles.map(p => {
        const main = p.is_main ?? (p.username.toLowerCase() === String(config?.roblox_username || "").toLowerCase());
        const preferred = priority.includes(p.user_id);
        const status = main ? "Main window" : p.status?.state || (p.missing ? "Waiting for Roblox" : p.calibrated ? "Ready" : "Needs profile calibration");
        const activeTasks = profileTaskGroups.flatMap(group => group.tasks).filter(([id]) => profileTaskEnabled(p,id));
        return <article key={p.user_id} className={"profile-card" + (main ? " profile-main" : "")}>
          <div className="profile-heading">
            <div className="profile-identity">
              <span className="profile-avatar" aria-hidden="true">@</span>
              <div><h4>{p.username}</h4>
                <span className="profile-status">{t(main ? "Main window" : "Secondary account")}</span>
              </div>
            </div>
            <div className="profile-badges">
              {!main && <span className={"profile-badge" + (status === "Needs profile calibration" ? " needs-calibration" : "")}>{t(status)}</span>}
              {!main && p.missing && <span className="profile-badge">{t("Offline")}</span>}
              {!main && p.saved && <span className="profile-badge">{t("Saved profile")}</span>}
              {!main && !p.calibrated && status !== "Needs profile calibration" && <span className="profile-badge needs-calibration">{t("Needs profile calibration")}</span>}
              {!main && preferred && <span className="profile-badge preferred">{t("Priority")}</span>}
              {!main && isMacroRunning && p.selected && <span className="profile-badge preferred">{t("Selected for this cycle")}</span>}
            </div>
          </div>
          {main ? <p className="profile-main-note">{t("Uses the main macro settings and calibrations.")}</p> : <>
            <div className="profile-overview">
              <ToggleSwitch label={t("Prefer on next Start")} description={t("Give this account priority in the next cycle.")}
                checked={preferred} disabled={!preferred && priority.length >= 2}
                onChange={value => updateConfig("open_profile_priority",value ? [...priority,p.user_id] : priority.filter(i => i !== p.user_id))}/>
              <div className="profile-stat"><span>{t("Fish caught")}</span><strong>{p.totals?.fishing ?? 0}</strong></div>
              <div className="profile-stat"><span>{t("Craft attempts")}</span><strong>{p.totals?.craft ?? 0}</strong></div>
            </div>
            <div className="profile-task-summary">
              <span>{t("Enabled activities")}: <b>{activeTasks.length}</b></span>
              <div className="profile-chips">{activeTasks.length ? activeTasks.map(([id,label])=><span key={id}>{t(label)}</span>) : <span className="profile-no-tasks">{t("No activities selected")}</span>}</div>
            </div>
            <div className="profile-editor-actions">
              <button className="btn btn-accent" type="button" onClick={() => setEditingProfile(p)}>
                {t(isMacroRunning ? "View profile settings" : "Edit profile settings")}
              </button>
              {isMacroRunning && <span className="form-hint">{t("Stop the cycle to edit a profile.")}</span>}
            </div>
          </>}
        </article>;
      })}
      </div>
      <details className="multi-advanced profile-global-alerts"><summary>{t("Alerts from other windows")}</summary>
        <p className="muted">{t("Biome and aura detection continue while accounts wait for their turn.")}</p>
        <ToggleSwitch label={t("Instance alerts")} checked={config?.open_profiles_alerts !== false} onChange={value=>updateConfig("open_profiles_alerts",value)}/>
        <ToggleSwitch label={t("Rare biomes only")} checked={config?.open_profiles_rare_biomes_only !== false} onChange={value=>updateConfig("open_profiles_rare_biomes_only",value)}/>
        <ToggleSwitch label={t("Aura alerts")} checked={config?.open_profiles_aura_alerts !== false} onChange={value=>updateConfig("open_profiles_aura_alerts",value)}/>
        <div className="alert-config-row"><label><span>{t("Aura rarity threshold")}</span><input type="number" min={0} max={Number.MAX_SAFE_INTEGER} step={1}
          key={String(config?.open_profiles_aura_min_rarity ?? 99000001)} defaultValue={Number(config?.open_profiles_aura_min_rarity ?? 99000001)} onBlur={e=>{const n=e.currentTarget.valueAsNumber;if(Number.isSafeInteger(n)&&n>=0)updateConfig("open_profiles_aura_min_rarity",n);else e.currentTarget.value=String(config?.open_profiles_aura_min_rarity??99000001);}}/></label></div>
      </details>
      {message && <p className="multi-feedback" role="status">{message}</p>}
    </section>}
    {state.enabled && !profilesMode && <details className="card multi-advanced">
      <summary>{t("Advanced settings")}</summary>
      <p className="muted">{t("Locks")}: {launcher.mutex_held ? "✓ " + t("Roblox singleton lock active") : (launcher.mutex_note || "—")} · {launcher.cookie_lock_held ? "✓ " + t("cookie file locked") : (launcher.cookie_lock_note || "—")}</p>
      <div className="card">
        <div className="card-header">
          <div className="card-icon">📨</div>
          <div>
            <h3>{t("Dedicated Discord webhook")}</h3>
            <p>{t("A separate webhook for multi-instance status: when the mode is running and how many windows it tracks (start, windows opened/closed, stop). Leave empty to reuse your main webhook list.")}</p>
          </div>
        </div>
        <div className="alert-config-row"><label><span>{t("Webhook URL")}</span><input type="password" autoComplete="off" placeholder="https://discord.com/api/webhooks/..." value={dedicatedWebhook} onChange={(e) => updateDedicatedWebhook(e.target.value)} /></label></div>
        {dedicatedWebhook.trim() && !isDiscordWebhookUrl(dedicatedWebhook) && <p role="alert" style={{ color: "var(--warning)" }}>
          {t("Not a Discord webhook URL. EndSol skips this address.")}
        </p>}
        {dedicatedWebhook.trim() && <>
          <ToggleSwitch label={t("Enabled")} checked={!disabledUrls.includes(dedicatedWebhook.trim())}
            onChange={(value) => updateConfig("webhook_disabled_urls", updateWebhookJoinRestriction(disabledUrls, dedicatedWebhook, !value))} />
          {!disabledUrls.includes(dedicatedWebhook.trim()) && <ToggleSwitch label={t("Join Server only for rare biomes")}
            checked={joinRestrictions.includes(dedicatedWebhook.trim())}
            onChange={(value) => updateConfig("webhook_rare_join_only_urls", updateWebhookJoinRestriction(joinRestrictions, dedicatedWebhook, value))} />}
        </>}
      </div>
      <div className="card">
        <div className="card-header">
          <div className="card-icon">⏱️</div>
          <div>
            <h3>{t("Jump timing")}</h3>
            <p>{t("Wait after focusing a secondary window and after each jump. Raise both on weak hardware / low FPS so jumps are not dropped.")}</p>
          </div>
        </div>
        <div className="alert-config-row"><label><span>{t("Focus wait (seconds)")}</span><input type="number" min={0.2} max={5} step={0.1} value={Number(config?.multi_instance_jump_focus_wait ?? 1.0)} onChange={(e) => updateConfig("multi_instance_jump_focus_wait", Math.min(5, Math.max(0.2, Number(e.target.value) || 1.0)))} /></label><label><span>{t("Jump settle wait (seconds)")}</span><input type="number" min={0.2} max={5} step={0.1} value={Number(config?.multi_instance_jump_settle_wait ?? 1.0)} onChange={(e) => updateConfig("multi_instance_jump_settle_wait", Math.min(5, Math.max(0.2, Number(e.target.value) || 1.0)))} /></label></div>
      </div>
      <div className="card">
        <div className="card-header">
          <div className="card-icon">🔔</div>
          <div>
            <h3>{t("Alerts from other windows")}</h3>
            <p>{t("Reads every window's own Roblox log and sends biome, aura and disconnect alerts to your webhooks. The main instance is covered by the main detector.")}</p>
          </div>
        </div>
        <ToggleSwitch label={t("Instance alerts")} description={t("Rare biomes + auras above the rarity threshold + disconnects, per window.")} checked={!!config?.multi_instance_alerts} onChange={(value) => updateConfig("multi_instance_alerts", value)} />{config?.multi_instance_alerts && <><div className="alert-config-row"><label><span>{t("Aura rarity threshold")}</span><input type="number" min={0} step={1000} value={Number(config?.multi_instance_aura_min_rarity ?? 100000)} onChange={(e) => updateConfig("multi_instance_aura_min_rarity", Number(e.target.value) || 0)} /></label></div><ToggleSwitch label={t("Rare biomes only")} checked={config?.multi_instance_alert_rare_biomes_only !== false} onChange={(value) => updateConfig("multi_instance_alert_rare_biomes_only", value)} /><p className="muted">{t("Alerts use your normal Discord webhook list. Threshold 0 = every aura roll.")}</p></>}
      </div>
      <div className="card">
        <div className="card-header">
          <div className="card-icon">🧾</div>
          <div>
            <h3>{t("Queue status")}</h3>
            <p>{t("Secondary windows are processed in launch order. If one is closed or can't be focused, it's skipped and the rest continue.")}</p>
          </div>
        </div>
        <p className="runtime-line">{t("Last action")}: <b>{state.last_action?.status || t("No actions yet")}</b>
          {" / "}{t("Reason")}: {state.last_action?.reason || "-"}{" / "}{t("Time")}: {time}</p>
      </div>
    </details>}
  </main>;
}
