import { useEffect, useMemo, useState } from "react";
import type { AppConfig } from "../contexts/ConfigContext";
import type { BiomeCatalog } from "../data/biomes";
import { AutoPopBuffSettings } from "../pages/AutoPopBuffPage";
import type { AutoPopBiomeMap } from "../pages/AutoPopBuffPage";

type Props = {
  loadouts?: AutoPopBiomeMap;
  customItems?: string[];
  getCatalog: () => Promise<Record<string, { display_name?: string; color?: string; category?: string }>>;
  save: (loadouts: AutoPopBiomeMap, customItems: string[]) => Promise<void>;
};

export function AndroidAutoPopPage({ loadouts, customItems, getCatalog, save }: Props) {
  const [catalog, setCatalog] = useState<BiomeCatalog>({});
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    void getCatalog().then(raw => {
      if (!active) return;
      setCatalog(Object.fromEntries(Object.entries(raw).map(([name, entry]) => [name, {
        display_name: entry.display_name ?? name,
        color: entry.color ?? "#9ca3af",
        category: entry.category ?? "other",
      }])));
    }).catch(reason => { if (active) setError(String(reason)); });
    return () => { active = false; };
  }, [getCatalog]);

  const config = useMemo<AppConfig>(() => ({
    webhook_url: [], private_server_link: "", biome_notifier: {}, biome_counts: {},
    auto_pop_biomes: loadouts ?? {}, custom_auto_pop_buffs: customItems ?? [],
  }), [loadouts, customItems]);

  return <>
    {error && <p role="alert" className="port-error">{error}</p>}
    <AutoPopBuffSettings config={config} setConfig={() => {}} useDesktopApi={false}
      biomeCatalog={catalog}
      contextColors={Object.fromEntries(Object.entries(catalog).map(([name, entry]) =>
        [name, entry.color.replace(/^0x/i, "#")]))}
      error={null} saveConfig={async next => {
        try {
          setError("");
          await save(next.auto_pop_biomes ?? {}, next.custom_auto_pop_buffs ?? []);
        } catch (reason) { setError(String(reason)); }
      }} />
  </>;
}
