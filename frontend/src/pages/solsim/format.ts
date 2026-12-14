import type { SimRunner } from "../../data/simRunner";
import type { SimSession } from "../../data/simSession";
import type { SimSettings } from "../../data/simSave";

export type SimPanel = {
  sim: SimSession;
  runner: SimRunner;
  next: ReturnType<SimSession["preview"]>;
  configure: (patch: Partial<SimSettings>) => void;
};

const amount = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
const rate = new Intl.NumberFormat("en-US", { maximumSignificantDigits: 4, style: "percent" });
const time = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" });

export const fmt = (n: number) => amount.format(n);
export const percent = (n: number) => rate.format(n);
export const stamp = (ts: number) => time.format(ts);
export const display = (name: string) => name.replaceAll("_", " ");
export const delay = (ms: number) => (ms / 1000).toFixed(ms % 10 ? 3 : 2);
export const span = (seconds: number) => {
  const hour = Math.floor(seconds / 3600);
  const two = (n: number) => String(Math.floor(n % 60)).padStart(2, "0");
  return (hour ? hour + ":" : "") + two(seconds / 60) + ":" + two(seconds);
};
