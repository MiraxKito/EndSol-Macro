import { useRef, useState } from "react";
import type { PointerEvent } from "react";

type Point = [number, number];
type Region = [number, number, number, number];
type Frame = { image: string; width: number; height: number; rotation?: number };

const fields = [
  ["inventory_menu", "Open inventory", 2],
  ["inventory_close_button", "Close inventory", 2],
  ["items_tab", "Items tab", 2],
  ["search_bar", "Search bar", 2],
  ["first_item_inventory_slot_pos", "First item slot", 2],
  ["inventory_item_name_region", "Selected item name area", 4],
  ["amount_box", "Amount box", 2],
  ["inventory_amount_region", "Amount text area", 4],
  ["use_button", "Use button", 2],
] as const;

type Field = typeof fields[number];
export type InventoryCalibration = Omit<Frame, "image"> & { marks: Partial<Record<Field[0], Point | Region>> };

type Props = {
  calibration?: InventoryCalibration;
  onChange: (value: InventoryCalibration) => void;
  getFrame: () => Promise<Frame>;
  showPreview: (value: object) => Promise<unknown>;
  save: () => Promise<unknown>;
  t: (value: string) => string;
};

const sameScreen = (a: Omit<Frame, "image">, b: Omit<Frame, "image">) =>
  a.width === b.width && a.height === b.height && a.rotation === b.rotation;

export function AndroidInventoryCalibration({ calibration, onChange, getFrame, showPreview, save, t }: Props) {
  const [frame, setFrame] = useState<Frame>();
  const [field, setField] = useState<Field>(fields[0]);
  const [draft, setDraft] = useState<Region>();
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const first = useRef<Point | null>(null);
  const marks = calibration?.marks ?? {};
  const complete = fields.filter(([key]) => marks[key]).length;

  async function perform(action: () => Promise<unknown>, feedback = "") {
    setBusy(true);
    setError("");
    setMessage("");
    try { await action(); setMessage(feedback); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setBusy(false); }
  }

  function point(event: PointerEvent<HTMLImageElement>): Point {
    const bounds = event.currentTarget.getBoundingClientRect();
    return [
      Math.max(0, Math.min(frame!.width - 1, Math.floor((event.clientX - bounds.left) * frame!.width / bounds.width))),
      Math.max(0, Math.min(frame!.height - 1, Math.floor((event.clientY - bounds.top) * frame!.height / bounds.height))),
    ];
  }

  function region(start: Point, end: Point): Region {
    return [Math.min(start[0], end[0]), Math.min(start[1], end[1]),
      Math.abs(start[0] - end[0]) + 1, Math.abs(start[1] - end[1]) + 1];
  }

  const visible = draft ?? (calibration && frame && sameScreen(calibration, frame) ? marks[field[0]] : undefined);

  return <details className="port-inventory-calibration">
    <summary>{t("Inventory calibration")} · {complete}/{fields.length}</summary>
    <p>{t("Capture the closed inventory, open Items tab and selected item in Roblox as needed. For each screen, tap Frame in Roblox and load it here.")}</p>
    <div className="port-row">
      <button disabled={busy} onClick={() => void perform(async () => { setFrame(await getFrame()); setDraft(undefined); })}>
        {t("Load saved game frame")}
      </button>
      <button disabled={!complete || busy} onClick={() => void perform(() => showPreview({
        width: calibration?.width, height: calibration?.height, rotation: calibration?.rotation,
        marks: Object.values(marks).map(box => ({ box })),
      }), "Return to Roblox and tap Check.")}>{t("Calibration preview")}</button>
      <button disabled={!complete || busy} onClick={() => void perform(save, "Changes saved.")}>{t("Save changes")}</button>
    </div>
    {message && <p role="status">{t(message)}</p>}
    {error && <p role="alert" className="port-error">{t(error)}</p>}
    <label>{t("Game control")} <select value={field[0]} onChange={event => {
      setField(fields.find(entry => entry[0] === event.target.value) ?? fields[0]);
      setDraft(undefined);
    }}>
      {fields.map(entry => <option key={entry[0]} value={entry[0]}>{marks[entry[0]] ? "✓ " : ""}{t(entry[1])}</option>)}
    </select></label>
    {frame && <>
      <p>{t(field[2] === 2 ? "Tap the selected control on the frame." : "Drag a box around only the selected text.")}</p>
      {calibration && !sameScreen(calibration, frame) && <p role="status">{t("The new frame has a different size or orientation. Marking it starts a separate calibration.")}</p>}
      <div className="port-frame">
        <img src={frame.image} alt={t("Game frame")} draggable={false}
          onPointerDown={event => {
            first.current = point(event);
            event.currentTarget.setPointerCapture(event.pointerId);
            setDraft(region(first.current, first.current));
          }}
          onPointerMove={event => {
            if (first.current && field[2] === 4) setDraft(region(first.current, point(event)));
          }}
          onPointerCancel={() => { first.current = null; setDraft(undefined); }}
          onPointerUp={event => {
            if (!first.current) return;
            const last = point(event);
            const box = field[2] === 2 ? last : region(first.current, last);
            first.current = null;
            setDraft(undefined);
            if (box.length === 4 && (box[2] < 4 || box[3] < 4)) return;
            const previous = calibration && sameScreen(calibration, frame) ? calibration.marks : {};
            onChange({
              width: frame.width, height: frame.height, rotation: frame.rotation,
              marks: { ...previous, [field[0]]: box },
            });
          }} />
        {visible && <span className="port-mark" style={{
          left: `${100 * visible[0] / frame.width}%`, top: `${100 * visible[1] / frame.height}%`,
          width: `${100 * (visible[2] ?? 2) / frame.width}%`, height: `${100 * (visible[3] ?? 2) / frame.height}%`,
        }} />}
      </div>
    </>}
  </details>;
}
