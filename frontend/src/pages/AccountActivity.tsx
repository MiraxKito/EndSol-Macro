import { useCallback, useEffect, useRef, useState } from "react";
import { useT } from "../i18n";
import ToggleSwitch from "../components/ToggleSwitch";

type Account = { userid: string; username: string };
type Settings = Record<string, boolean>;
type Activity = { success: boolean; error?: string; events: { kind: string; value: string; at: number }[]; counts: Record<string, number>; settings?: Settings };
const kinds = { biome: "Biome changes", aura: "Aura equips", disconnect: "Disconnects" } as const;
const systemKinds: Record<string, string> = { started: "Monitor started", windows: "Window count", stopped: "Monitor paused" };

const bindingLabels: Record<string, string> = {
  foreground: "Verified · foreground", background: "Verified · background", minimized: "Verified · minimized",
  unconfirmed: "No confirmed window from this launcher session", ambiguous: "Window identity is ambiguous",
  unlinked: "Account is no longer linked", unavailable: "Window check unavailable",
};

function History({ uid }: { uid: string }) {
  const t = useT();
  const api = window.pywebview?.api;
  const [view, setView] = useState<Activity | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(true);
  const [binding, setBinding] = useState("");
  const [checking, setChecking] = useState(false);
  const checkBinding = async () => {
    setChecking(true); setBinding("");
    try {
      const res = await api?.check_account_window_binding?.(uid);
      setBinding(bindingLabels[String(res?.status)] || bindingLabels.unavailable);
    } catch { setBinding(bindingLabels.unavailable); }
    finally { setChecking(false); }
  };
  const generation = useRef(0);
  const locked = useRef(false);
  const load = useCallback(async (patch?: Settings) => {
    if (locked.current) return;
    locked.current = true;
    const id = ++generation.current;
    setBusy(true); setError("");
    try {
      if (!api?.account_activity_profile || !api?.multi_session_history) throw new Error("Restart the updated panel to load account history.");
      const res: Activity = uid === "main" ? await api.multi_session_history() : await api.account_activity_profile(uid, patch ?? null);
      if (!res.success) throw new Error(res.error || "Account history unavailable");
      if (id === generation.current) setView(res);
    } catch (e) {
      if (id === generation.current) setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (id === generation.current) { setBusy(false); locked.current = false; }
    }
  }, [api, uid]);
  useEffect(() => {
    void load();
    return () => { ++generation.current; locked.current = false; };
  }, [load]);

  return <>
    {uid !== "main" && <p className="muted">{t("Records new events from confirmed secondary clients launched from this panel while instance alerts and the macro are running. These switches affect local history, not Discord or game controls.")}</p>}
    {view && uid !== "main" && Object.entries(kinds).map(([k, label]) =>
      <ToggleSwitch key={k} label={t(label)} description={t("Recorded") + ": " + (view.counts[k] || 0)} disabled={busy}
        checked={view.settings?.["profile_watch_" + k] === true}
        onChange={v => void load({ ["profile_watch_" + k]: v })} />)}
    {uid !== "main" && <div className="alert-config-row"><button type="button" className="btn btn-secondary" disabled={checking} title={t("Checks the linked account without switching windows or sending input.")} onClick={() => void checkBinding()}>{t("Check window identity")}</button>
      {binding && <span className="muted" role="status">{t("Last identity check")}: {t(binding)}</span>}</div>}
    {error && <p className="form-hint" role="alert">{t(error)}</p>}
    <div className="alert-config-row"><button type="button" className="btn btn-secondary" disabled={busy} onClick={() => void load()}>{t("Refresh history")}</button></div>
    {view && (view.events.length ? <ul className="account-history">{view.events.map((e, i) =>
      <li key={i}><time dateTime={new Date(e.at * 1000).toISOString()}>{new Date(e.at * 1000).toLocaleString()}</time>{" · "}{t(systemKinds[e.kind] || kinds[e.kind as keyof typeof kinds] || e.kind)}{e.value && ": " + e.value}</li>)}</ul> : <p className="muted">{t("No recorded events yet.")}</p>)}
  </>;
}

export default function AccountActivity({ accounts }: { accounts: Account[] }) {
  const t = useT();
  const [choice, setChoice] = useState("main");
  const uid = accounts.some(a => String(a.userid) === choice) ? choice : "main";
  return <section className="card">
    <div className="card-header"><div><h3>{t("Account activity profiles")}</h3>
      <p>{t("Main keeps the shared session history. Account settings and counts stay with the Roblox user ID after relinking.")}</p></div></div>
    <div className="alert-config-row"><label><span>{t("Activity profile")}</span><select value={uid} onChange={e => setChoice(e.target.value)}>
      <option value="main">{t("Main · shared session")}</option>
      {accounts.filter(a => a.userid).map(a => <option key={String(a.userid)} value={String(a.userid)}>@{a.username}</option>)}
    </select></label></div>
    <History key={uid} uid={uid} />
  </section>;
}
