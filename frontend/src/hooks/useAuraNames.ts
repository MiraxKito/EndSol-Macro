import { useEffect, useState } from "react";

let cached: string[] = [];
let updated = 0;
let pending: Promise<string[]> | null = null;
const maxAge = 60_000;

function catalogNames(data: Record<string, unknown>) {
  return Object.entries(data).flatMap(([key, item]) => {
    if (!item || typeof item !== "object" || Array.isArray(item)) return [];
    const row = item as Record<string, unknown>;
    const label = row.display_name || (key.includes("|") ? row.name : key) || key;
    return [String(label).replace(/_/g, " ").replace(/\|/g, " : ")];
  });
}

async function fetchNames() {
  const api = window.pywebview?.api;
  if (!api) return cached;
  const raw = api.get_aura_names
    ? await api.get_aura_names()
    : catalogNames(await api.get_full_aura_data());
  const byName = new Map<string, string>();
  for (const value of raw) {
    if (typeof value !== "string") continue;
    const label = value.trim().replace(/\s+/g, " ");
    if (label && !/[<>{}\[\]|,]/.test(label)) byName.set(label.normalize("NFKC").toLowerCase(), label);
  }
  if (byName.size) {
    cached = Array.from(byName.values()).sort((a, b) => a.localeCompare(b, "en", { sensitivity: "base" }));
    updated = Date.now();
  }
  return cached;
}

function readNames() {
  if (cached.length && Date.now() - updated < maxAge) return Promise.resolve(cached);
  // A page may contain several comma-separated fields. They share one bridge call.
  return pending ??= fetchNames().catch(() => cached).finally(() => { pending = null; });
}

export function useAuraNames(enabled = true): string[] {
  const [names, setNames] = useState(cached);
  useEffect(() => {
    if (!enabled) return;
    let alive = true;
    let timer: number | undefined;
    let retries = 0;
    const sync = () => {
      window.clearTimeout(timer);
      void readNames().then(rows => {
        if (!alive) return;
        setNames(rows);
        if (!rows.length && retries++ < 10) timer = window.setTimeout(sync, Math.min(3000, 400 * retries));
      });
    };
    sync();
    window.addEventListener("pywebviewready", sync);
    window.addEventListener("focus", sync);
    return () => {
      alive = false;
      window.clearTimeout(timer);
      window.removeEventListener("pywebviewready", sync);
      window.removeEventListener("focus", sync);
    };
  }, [enabled]);
  return names;
}
