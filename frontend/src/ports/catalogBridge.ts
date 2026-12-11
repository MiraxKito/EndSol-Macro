import { mergeSettingsEdit } from "../data/settingsEdit";
type Call = <T>(op: string, args?: object) => Promise<T>;

export function attachCatalogBridge(call: Call) {
  const load = (category: string) => call<Record<string, Record<string, unknown>>>("catalog", { category });
  const getConfig = async () => {
    const [panel, stored] = await Promise.all([
      call<{ language?: string }>("get_config"), call<Record<string, unknown>>("view_load"),
    ]);
    return { ...stored, panel_language: panel.language ?? "en" };
  };
  const media = async (value: string) => {
    try {
      const url = new URL(value);
      if (url.protocol === "https:" && [
        "static.wikia.nocookie.net", "sol-rng.fandom.com", "cdn.jsdelivr.net",
      ].includes(url.hostname)) return { success: true, local_url: url.href };
    } catch { /* Older catalog entries may contain placeholder paths. */ }
    return { success: false };
  };
  const api = {
    get_config: getConfig,
    save_config_patch: async (changes: Record<string, unknown>, before: Record<string, unknown>) => {
      const current = await getConfig();
      const next = mergeSettingsEdit(current, before, changes) as Record<string, unknown>;
      await call("view_save", next);
      return { success: true };
    },
    save_config: async (value: Record<string, unknown>) => { await call("view_save", value); },
    get_full_biome_data: () => load("biomes"),
    get_full_aura_data: () => load("auras"),
    get_full_item_data: () => load("items"),
    get_full_gauntlet_data: () => load("gauntlets"),
    get_full_achievement_data: () => load("achievements"),
    get_full_npc_data: () => load("npcs"),
    get_aura_detail: async (name: string) => (await load("auras"))[name] ?? {},
    get_biome_detail: async (name: string) => (await load("biomes"))[name] ?? {},
    ensure_media_cached: media,
    ensure_media_thumbnail: media,
    sim_load_save: async () => ({ success: true, data: await call("sim_load") }),
    sim_save_state: async (value: object) => { await call("sim_save", value); },
  };
  window.pywebview = { api: api as unknown as NonNullable<Window["pywebview"]>["api"] };
}
