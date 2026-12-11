import { useRef, useState } from "react";
import type { PointerEvent } from "react";

type Point = [number, number];
type Region = [number, number, number, number];
type Capture = { image: string; width: number; height: number; rotation?: number };
export type BiomeWatch = { enabled: boolean; source?: "label" | "chat"; width?: number; height?: number; rotation?: number; region?: Region };
export type BiomeStatus = { state: string; name: string; delivery: string };
type Props = {
  settings: BiomeWatch;
  status?: BiomeStatus;
  change: (value: BiomeWatch) => void;
  save: () => Promise<unknown>;
  capture: () => Promise<Capture>;
  preview: () => Promise<unknown>;
  frameAvailable: boolean;
  t: (label: string) => string;
};

const states: Record<string, string> = {
  off: "Biome detection is off.",
  waiting: "Waiting for a Roblox frame.",
  geometry: "Game size or orientation changed. Capture a new frame.",
  unreadable: "No recognized biome in the marked region.",
  tracking: "Watching the marked region.",
};

export function BiomeWatchPanel({ settings, status, change, save, capture, preview, frameAvailable, t }: Props) {
  const [frame, setFrame] = useState<Capture>();
  const [selection, setSelection] = useState<Region>();
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const start = useRef<Point | null>(null);
  const [busy, setBusy] = useState(false);

  function position(event: PointerEvent<HTMLImageElement>): Point {
    const area = event.currentTarget.getBoundingClientRect();
    return [Math.max(0, Math.min(frame!.width - 1, Math.floor((event.clientX - area.left) * frame!.width / area.width))),
      Math.max(0, Math.min(frame!.height - 1, Math.floor((event.clientY - area.top) * frame!.height / area.height)))];
  }

  function mark(event: PointerEvent<HTMLImageElement>) {
    const first = start.current;
    if (!first) return;
    const last = position(event);
    setSelection([Math.min(first[0], last[0]), Math.min(first[1], last[1]), Math.abs(first[0] - last[0]) + 1, Math.abs(first[1] - last[1]) + 1]);
  }

  async function perform(action: () => Promise<unknown>, feedback = "") {
    setError("");
    setMessage("");
    setBusy(true);
    try { await action(); setMessage(feedback); }
    catch (reason) { setError(String(reason)); }
    finally { setBusy(false); }
  }

  return <section>
    <h2>{t("Biome detection")}</h2>
    <p role="status">{t(states[status?.state ?? "off"] ?? states.waiting)} {status?.name && <strong>{status.name}</strong>}</p>
    {status?.delivery === "failed" && <p role="alert">{t("Biome detected. Webhook delivery could not be confirmed.")}</p>}
    <p>{t(settings.source === "chat"
      ? "Open Server Message chat in Roblox. Capture and mark the part that shows English biome announcements."
      : "In Roblox, tap Frame while the English biome label is visible. Load the frame and mark only that label.")}</p>
    <label>{t("Detection source")} <select value={settings.source ?? "label"} onChange={event => {
      const source = event.target.value === "chat" ? "chat" : "label";
      change({ ...settings, source, region: undefined });
      setSelection(undefined);
    }}>
      <option value="label">{t("Biome name")}</option>
      <option value="chat">{t("Server Message chat")}</option>
    </select></label>
    <label><input type="checkbox" checked={settings.enabled} onChange={event => change({ ...settings, enabled: event.target.checked })} />
      {t("Enable biome detection")}</label>
    <div className="port-row">
      <button disabled={!frameAvailable || busy} onClick={() => void perform(async () => {
        const next = await capture();
        setFrame(next);
        setSelection(next.width === settings.width && next.height === settings.height &&
          (settings.rotation === undefined || settings.rotation === next.rotation) ? settings.region : undefined);
      })}>{t("Load saved game frame")}</button>
      <button disabled={!settings.region || busy} onClick={() => void perform(preview, "Return to Roblox and tap Check.")}>{t("Calibration preview")}</button>
      <button disabled={(settings.enabled && !settings.region) || busy} onClick={() => void perform(save, "Changes saved.")}>{t("Save changes")}</button>
    </div>
    {message && <p role="status">{t(message)}</p>}
    {error && <p role="alert" className="port-error">{error}</p>}
    {frame && <div className="port-frame">
      <img src={frame.image} alt={t("Game frame")} draggable={false}
        onPointerDown={event => { start.current = position(event); event.currentTarget.setPointerCapture(event.pointerId); mark(event); }}
        onPointerMove={mark}
        onPointerCancel={() => { start.current = null; }}
        onPointerUp={event => {
          if (!start.current) return;
          const [x, y] = start.current;
          const [lastX, lastY] = position(event);
          const region: Region = [Math.min(x, lastX), Math.min(y, lastY), Math.abs(x - lastX) + 1, Math.abs(y - lastY) + 1];
          start.current = null;
          setSelection(region);
          change({ ...settings, width: frame.width, height: frame.height, rotation: frame.rotation, region });
        }} />
      {selection && <span className="port-mark" style={{
        left: `${100 * selection[0] / frame.width}%`, top: `${100 * selection[1] / frame.height}%`,
        width: `${100 * selection[2] / frame.width}%`, height: `${100 * selection[3] / frame.height}%`,
      }} />}
    </div>}
  </section>;
}
