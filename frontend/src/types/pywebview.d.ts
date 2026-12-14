type WebhookDelivery = { success: boolean; sent: number; total: number };

interface PyWebViewApi {
  get_config(): Promise<Record<string, unknown>>;
  get_jake_recipes(): Promise<Record<"gear" | "aura" | "item", string[]>>;
  save_config(config: Record<string, unknown>): Promise<void>;
  save_config_patch(changes: Record<string, unknown>, before?: Record<string, unknown>): Promise<{ success: boolean }>;
  get_developer_notice_seen?(): Promise<boolean>;
  dismiss_developer_notice?(): Promise<boolean>;
  get_multi_instance_state(): Promise<Record<string, unknown>>;
  set_multi_instance_enabled(enabled: boolean): Promise<{ success: boolean; error?: string }>;
  set_multi_instance_main(pid: number): Promise<{ success: boolean; main_pid?: number; error?: string }>;
  get_biome_data(): Promise<Record<string, string>>;
  get_biome_catalog(): Promise<import("../data/biomes").BiomeCatalog>;
  get_full_biome_data(): Promise<Record<string, unknown>>;
  get_full_aura_data(): Promise<Record<string, unknown>>;
  get_aura_names?(): Promise<string[]>;
  get_aura_detail?(auraName: string): Promise<Record<string, unknown>>;
  get_biome_detail?(biomeName: string): Promise<Record<string, unknown>>;
  ensure_media_thumbnail?(url: string, maxDim?: number): Promise<Record<string, unknown>>;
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
  open_macro_log?(): Promise<{ success: boolean }>;
  get_macro_logs(): Promise<{ lines: string[] }>;
  send_webhook_status(message: string, color: number): Promise<WebhookDelivery>;
  send_webhook(biome: string, message_type: string, event_type: "start" | "end", screenshot_path?: string): Promise<WebhookDelivery>;
  preview_aura_webhook(aura: string): Promise<string>;
  preview_biome_webhook(biome: string, event_type: "start" | "end", custom_title?: string, custom_description?: string, color_override?: string, webhook_index?: number): Promise<string>;
  apply_update(url: string, version: string): Promise<void>;
  check_obby_path_exists(): Promise<boolean>;
  open_appdata(): Promise<{ success: boolean; error?: string }>;
  open_url?(url: string): Promise<void>;
  check_winocr_status(): Promise<{ installed: boolean; version: string | null }>;
  create_calibration_window(key: string, mode: "point" | "region"): Promise<void>;
  take_calibration_screenshot(): Promise<[string, number, number]>;
  emit_calibration_result(data: Record<string, unknown>): Promise<void>;
  save_calibration_value(key: string, value: number[]): Promise<{ success: boolean; error?: string }>;
  align_camera(): Promise<{ success: boolean; error?: string }>;
  close_window(): Promise<void>;
  minimize_window(): Promise<void>;
  toggle_maximize(): Promise<void>;
}
declare global {
  interface Window { pywebview?: { api: PyWebViewApi } }
}
export {};
