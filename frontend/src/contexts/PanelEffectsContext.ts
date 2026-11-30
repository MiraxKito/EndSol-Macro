import { createContext, useEffect, useState } from "react";

export const PANEL_EFFECT_QUALITIES = ["auto", "full", "light", "static"] as const;
export type PanelEffectQuality = typeof PANEL_EFFECT_QUALITIES[number];
export type ActivePanelEffectQuality = Exclude<PanelEffectQuality, "auto">;

export const PanelEffectsContext = createContext<ActivePanelEffectQuality>("full");

export function normalizePanelEffectQuality(value: unknown): PanelEffectQuality {
  return PANEL_EFFECT_QUALITIES.find(quality => quality === value) ?? "auto";
}

export function usePanelEffectQuality(preference: PanelEffectQuality, gpuAllowed: boolean, active: boolean): ActivePanelEffectQuality {
  const [autoQuality, setAutoQuality] = useState<"light" | "static" | null>(null);
  const quality = preference === "auto" ? autoQuality ?? (gpuAllowed ? "full" : "light") : preference;

  useEffect(() => {
    if (preference !== "auto" || quality === "static" || !active) return;

    const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
    let frame = 0;
    let previous = 0;
    let measuredFrom = 0;
    let lateTime = 0;
    let slowWindows = 0;

    function measure(now: number) {
      if (!measuredFrom) measuredFrom = now;
      if (previous) lateTime += Math.max(0, now - previous - 34);
      previous = now;
      const elapsed = now - measuredFrom;
      if (elapsed >= 1000) {
        slowWindows = lateTime / elapsed > .22 ? slowWindows + 1 : 0;
        measuredFrom = now;
        lateTime = 0;
        if (slowWindows >= 2) {
          setAutoQuality(quality === "full" ? "light" : "static");
          return;
        }
      }
      frame = requestAnimationFrame(measure);
    }

    const sync = () => {
      cancelAnimationFrame(frame);
      previous = measuredFrom = lateTime = slowWindows = 0;
      if (!document.hidden && !motion.matches) frame = requestAnimationFrame(measure);
    };
    sync();
    document.addEventListener("visibilitychange", sync);
    motion.addEventListener("change", sync);
    return () => {
      cancelAnimationFrame(frame);
      document.removeEventListener("visibilitychange", sync);
      motion.removeEventListener("change", sync);
    };
  }, [active, preference, quality]);

  return quality;
}
