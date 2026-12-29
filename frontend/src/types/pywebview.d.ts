type WebhookDelivery = { success: boolean; sent: number; total: number };
type JournalCursor = [string, number];
type JournalRow = { text: string; module: string; level: string; time: string | null; attempt: string | null; run: string | null };
type JournalPage = { rows?: JournalRow[]; cursor?: JournalCursor | null; reset?: boolean; error?: string };
type SupportPreview = { token?: string; system?: Record<string, unknown>; log?: string[]; error?: string };

interface PyWebViewApi {
  get_config(): Promise<Record<string, unknown>>;
  get_jake_recipes(): Promise<Record<"gear" | "aura" | "item", string[]>>;
  save_config(config: Record<string, unknown>): Promise<void>;
  save_config_patch(changes: Record<string, unknown>, before?: Record<string, unknown>): Promise<{ success: boolean }>;
  get_developer_notice_seen?(): Promise<boolean>;
  dismiss_developer_notice?(): Promise<boolean>;
  open_profiles_view(): Promise<{profiles: {user_id:string; username:string; saved?:boolean; missing?:boolean; is_main?:boolean; fishing:boolean; craft:boolean; extra?:Record<string,boolean>; cadence?:Record<string,number>; options?:Record<string,string|boolean>; route:boolean; totals?:{fishing:number;craft:number}; calibrated:boolean; selected:boolean; status?: {state?:string; fishing_count?:number; craft_count?:number}}[]}>;
  open_profile_preset(id:string, preset:unknown): Promise<{success:boolean;error?:string}>;
  open_profile_edit(id:string, task:string, value:boolean|number|string|null): Promise<{success:boolean;error?:string}>;
  open_profile_config(id:string): Promise<import("../data/profileSettings").ProfileResponse>;
  open_profile_save_config(id:string, changes:Record<string,unknown>): Promise<import("../data/profileSettings").ProfileResponse>;
  open_profile_delete(id:string): Promise<{success:boolean;error?:string}>;
  open_profile_mark_calibration(id:string, key:string): Promise<{success:boolean;error?:string}>;

  get_multi_instance_state(): Promise<Record<string, unknown>>;
  set_multi_instance_enabled(enabled: boolean, expectedMode?:string): Promise<{ success: boolean; error?: string }>;
  set_multi_instance_main(pid: number): Promise<{ success: boolean; main_pid?: number; error?: string }>;
  get_biome_data(): Promise<Record<string, string>>;
  get_biome_catalog(): Promise<import("../data/biomes").BiomeCatalog>;
  get_full_biome_data(): Promise<Record<string, unknown>>;
  get_full_aura_data(): Promise<Record<string, unknown>>;
  get_aura_names?(): Promise<string[]>;
  get_aura_detail?(auraName: string): Promise<Record<string, unknown>>;
  get_biome_detail?(biomeName: string): Promise<Record<string, unknown>>;
  ensure_media_cached?(url: string): Promise<{ success: boolean; local_url?: string; error?: string }>;
  ensure_media_thumbnail?(url: string, maxDim?: number): Promise<Record<string, unknown>>;
  get_local_reset_status?(): Promise<Record<string, unknown>>;
  request_local_reset?(confirm: boolean): Promise<Record<string, unknown>>;
  cancel_local_reset?(): Promise<Record<string, unknown>>;
  reset_config_to_defaults?(): Promise<Record<string, unknown>>;
  get_remote_bot_status?(): Promise<{ running: boolean; enabled: boolean; core?: boolean }>;
  restart_remote_bot?(): Promise<Record<string, unknown>>;
  set_remote_access?(enabled: boolean): Promise<{ success: boolean; reason?: string; running?: boolean }>;
  test_aura_keybind?(): Promise<void>;
  get_rare_biome_custom(): Promise<Record<string, unknown>>;
  set_biome_detection(enabled: boolean): Promise<void | { success: boolean; cancelled?: boolean; offline?: boolean; pending?: boolean; starting?: boolean; error?: string }>;
  get_macro_status?(): Promise<string>;
  get_macro_version(): Promise<string>;
  get_active_modules(): Promise<{ modules: Record<string, { active: boolean; enabled: boolean }>; incompatibilities: string[]; rejoin_in_seconds?: number | null }>;
  open_current_roblox_log?(): Promise<{ success: boolean; unavailable?: boolean }>;
  open_macro_log?(): Promise<{ success: boolean }>;
  get_macro_logs(): Promise<{ lines: string[] }>;
  get_macro_journal?(cursor: JournalCursor | null, query: string, module: string, level: string): Promise<JournalPage>;
  preview_support_report?(): Promise<SupportPreview>;
  save_support_report?(token: string): Promise<{ success?: boolean; cancelled?: boolean; error?: string }>;
  get_daily_activity_history?(): Promise<{ days: Array<{ date: string; biomes?: number; auras?: number; fish?: number; merchants?: number; mm_pairs?: number; playtime_seconds?: number }> }>;
  send_webhook_status(message: string, color: number): Promise<WebhookDelivery>;
  send_webhook(biome: string, message_type: string, event_type: "start" | "end", screenshot_path?: string): Promise<WebhookDelivery>;
  preview_aura_webhook(aura: string): Promise<string>;
  preview_biome_webhook(biome: string, event_type: "start" | "end", custom_title?: string, custom_description?: string, color_override?: string, webhook_index?: number): Promise<string>;
  apply_update(url: string, version: string): Promise<void>;
  check_obby_path_exists(): Promise<boolean>;
  open_appdata(): Promise<{ success: boolean; error?: string }>;
  open_url?(url: string): Promise<void>;
  check_winocr_status(): Promise<{ installed: boolean; version: string | null }>;
  create_calibration_window(key: string, mode: "point" | "region"): Promise<{ success: boolean; reason?: string; error?: string }>;
  display_calibration_overview(fields: { key: string; label: string; color: string }[], hint: string): Promise<{ success: boolean; reason?: string }>;
  take_calibration_screenshot(): Promise<[string, number, number]>;
  emit_calibration_result(data: Record<string, unknown>): Promise<void>;
  save_calibration_value(key: string, value: number[]): Promise<{ success: boolean; error?: string }>;
  align_camera(): Promise<{ success: boolean; error?: string }>;
  close_window(): Promise<void>;
  minimize_window(): Promise<void>;
  toggle_maximize_window?(): Promise<void>;
}
declare global {
  interface Window { pywebview?: { api: PyWebViewApi } }
}
export {};
