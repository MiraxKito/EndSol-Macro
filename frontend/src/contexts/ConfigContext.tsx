import { createContext, useContext, useState, useEffect, useCallback, useRef } from "react";
import type { ReactNode } from "react";
import { changedSettings, mergeSettingsEdit } from "../data/settingsEdit";
import type { BiomeCatalog } from "../data/biomes";
export interface AppConfig {
    webhook_url: string[];
    private_server_link: string;
    roblox_username?: string;
    biome_notifier: Record<string, string>;
    biome_counts: Record<string, number>;
    merchant_counts?: Record<string, number>;
    enable_glitch_effect?: boolean;
    custom_biome_overrides?: Record<string, { color?: string; thumbnail_url?: string }>;
    [key: string]: any;
}

export type BiomeColorMap = Record<string, string>;

interface ConfigContextType {
    config: AppConfig | null;
    refreshConfig: () => Promise<void>;
    waitForSaves: () => Promise<boolean>;
    saveCalibration: (key: string, value: number[]) => Promise<void>;
    saveConfig: (newConfig: AppConfig) => Promise<void>;
    isLoading: boolean;
    error: string | null;
    // Session Timer & Macro State
    isMacroRunning: boolean;
    setMacroRunning: (running: boolean) => void;
    sessionDuration: number; // Accumulated ms
    lastStartTime: number | null; // Start time of current run
    biomeColors: BiomeColorMap;
    biomeCatalog: BiomeCatalog;
}

const ConfigContext = createContext<ConfigContextType | undefined>(undefined);

export function ConfigProvider({ children }: { children: ReactNode }) {
    const [config, setConfigState] = useState<AppConfig | null>(null);
    const [isLoading, setIsLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);

    const sequence = useRef(0);
    const pending = useRef(0);
    const writeQueue = useRef<Promise<void>>(Promise.resolve());
    const [saveFailed, setSaveFailed] = useState(false);
    const failed = useRef(false);
    // A just-blurred field may still be saving when the user clicks Start,
    // a test webhook, or a button that replaces the current profile.
    const waitForSaves = useCallback(async () => {
        while (pending.current) await writeQueue.current;
        return !failed.current;
    }, []);
    // Macro State
    const [isMacroRunning, setIsMacroRunningState] = useState(false);
    const [sessionDuration, setSessionDuration] = useState(0);
    const [lastStartTime, setLastStartTime] = useState<number | null>(null);
    const [biomeCatalog, setBiomeCatalog] = useState<BiomeCatalog>({});

    const started = useRef<number | null>(null);
    const setMacroRunning = useCallback((running: boolean) => {
        if (running === (started.current !== null)) return;
        setIsMacroRunningState(running);
        const now = Date.now();
        if (!running && started.current !== null) {
            const elapsed = Math.max(0, now - started.current);
            setSessionDuration(prev => prev + elapsed);
        }
        started.current = running ? now : null;
        setLastStartTime(started.current);
    }, []);

    useEffect(() => {
        // Wait for pywebview to be ready if it's not yet
        const initConfig = () => {
            if (window.pywebview && window.pywebview.api) {
                loadConfig();
            } else {
                window.addEventListener('pywebviewready', () => {
                    loadConfig();
                });
            }
        };
        initConfig();

        // Setup listener for Python to trigger frontend updates
        // In PyWebView, Python can call JS functions directly.
        // We expose a global function for Python to call when config updates.
        (window as any).onConfigUpdated = () => {
            console.log("Config updated remotely, refreshing values...");
            loadConfig();
        };
        (window as any).onStatsUpdated = () => {
            // Refresh shared values in place; this does not reload the page.
            loadConfig();
        };

        // Stale-page guard: the macro mutates config/stats in the background
        // (new biomes, counters, custom messages, webhook settings) without
        // always emitting a push. Re-pull quietly on tab switches, window
        // focus and a slow tick — values update in place, so nothing flickers
        // and no full window reload is needed.
        const refresh = () => { void loadConfig(); };
        window.addEventListener("endsol:refresh", refresh);
        window.addEventListener("focus", refresh);
        const refreshTimer = window.setInterval(refresh, 30000);

        return () => {
            delete (window as any).onConfigUpdated;
            delete (window as any).onStatsUpdated;
            window.removeEventListener("endsol:refresh", refresh);
            window.removeEventListener("focus", refresh);
            window.clearInterval(refreshTimer);
        };
    }, []);

    const loadConfig = async () => {
        if (pending.current) return;
        const request = ++sequence.current;
        try {
            console.log("Loading config...");
            if (!window.pywebview || !window.pywebview.api || typeof window.pywebview.api.get_config !== 'function') {
                console.warn("Pywebview API not available yet, mock or wait.");
                setTimeout(loadConfig, 100);
                return;
            }
            const data = await window.pywebview.api.get_config() as AppConfig;

            if (request !== sequence.current || pending.current) return;
            if (data.session_time) {
                const parts = data.session_time.split(":");
                if (parts.length === 3) {
                    const hours = parseInt(parts[0], 10) || 0;
                    const mins = parseInt(parts[1], 10) || 0;
                    const secs = parseInt(parts[2], 10) || 0;
                    const ms = (hours * 3600 + mins * 60 + secs) * 1000;
                    setSessionDuration(ms);
                    if (started.current !== null) {
                        started.current = Date.now();
                        setLastStartTime(started.current);
                    }
                }
            }

            setConfigState(data);
            setError(null);
            setIsLoading(false);

            try {
                const catalog = await window.pywebview.api.get_biome_catalog?.();
                if (request === sequence.current && !pending.current && catalog && typeof catalog === "object") {
                    setBiomeCatalog(catalog);
                }
            } catch (e) {
                console.warn("Could not load the biome catalog:", e);
            }
        } catch (err) {
            if (request !== sequence.current || pending.current) return;
            console.error("Failed to load config:", err);
            setError(String(err));
            setIsLoading(false);
        }
    };

    const queueWrite = (changes: Record<string, unknown>, before: Record<string, unknown>, write: () => Promise<void>) => {
        sequence.current++;
        pending.current++;
        setConfigState(latest => latest ? mergeSettingsEdit(latest, before, changes) as AppConfig : latest);
        const task = writeQueue.current.then(write);
        // Keep the queue usable after a failed edit. The original task still
        // rejects so callers don't display their success confirmation.
        writeQueue.current = task.catch(() => { failed.current = true; setSaveFailed(true); }).finally(() => {
            if (--pending.current === 0) void loadConfig();
        });
        return task;
    };

    const saveConfig = (edited: AppConfig): Promise<void> => {
        if (!config) return Promise.reject(new Error("Settings are not loaded."));
        const { changes, before } = changedSettings(config, edited);
        if (!Object.keys(changes).length) return Promise.resolve();
        return queueWrite(changes, before, async () => {
            const api = window.pywebview?.api;
            if (!api?.save_config_patch) throw new Error("Settings bridge is unavailable.");
            const result = await api.save_config_patch(changes, before);
            if (!result?.success) throw new Error("Settings were not saved.");
        });
    };

    // Coordinates use a dedicated API but must be ordered with other panel edits.
    const saveCalibration = (key: string, value: number[]) =>
        queueWrite({ [key]: value }, { [key]: config?.[key] }, async () => {
            const result = await window.pywebview?.api?.save_calibration_value?.(key, value);
            if (!result?.success) throw new Error(result?.error ?? "Could not save calibration.");
        });

    return (
        <ConfigContext.Provider value={{
            config, refreshConfig: loadConfig, waitForSaves, saveCalibration, saveConfig, isLoading, error,
            isMacroRunning, setMacroRunning, sessionDuration, lastStartTime,
            biomeCatalog, biomeColors: Object.fromEntries(Object.entries(biomeCatalog).map(([name, entry]) => [name, entry.color]))
        }}>
            {children}
            {saveFailed && <div role="alert" style={{ position: "fixed", bottom: 12, left: 12, right: 12, zIndex: 10000, background: "var(--bg-card, #202026)", border: "1px solid #e66", padding: 12 }}>
                {config?.panel_language === "ru"
                    ? "\u041d\u0435 \u0443\u0434\u0430\u043b\u043e\u0441\u044c \u0441\u043e\u0445\u0440\u0430\u043d\u0438\u0442\u044c \u043d\u0430\u0441\u0442\u0440\u043e\u0439\u043a\u0443. \u041f\u0440\u043e\u0432\u0435\u0440\u044c\u0442\u0435 \u0441\u0432\u043e\u0431\u043e\u0434\u043d\u043e\u0435 \u043c\u0435\u0441\u0442\u043e \u0438 \u0434\u043e\u0441\u0442\u0443\u043f \u043a \u043f\u0430\u043f\u043a\u0435 EndSol, \u0437\u0430\u0442\u0435\u043c \u043f\u043e\u0432\u0442\u043e\u0440\u0438\u0442\u0435 \u0438\u0437\u043c\u0435\u043d\u0435\u043d\u0438\u0435."
                    : "Could not save this setting. Check free disk space and access to the EndSol folder, then try the change again."}
                <button type="button" className="btn" onClick={() => { failed.current = false; setSaveFailed(false); }} style={{ marginLeft: 10 }}>OK</button>
            </div>}
        </ConfigContext.Provider>
    );
}

export function useConfig() {
    const context = useContext(ConfigContext);
    if (context === undefined) {
        throw new Error("useConfig must be used within a ConfigProvider");
    }
    return context;
}
