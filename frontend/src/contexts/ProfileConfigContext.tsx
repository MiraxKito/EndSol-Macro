import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { ConfigContext, useConfig, type AppConfig } from "./ConfigContext";
import { acceptProfileResponse, applyProfileEdit, profileEdit, type ProfileSettings } from "../data/profileSettings";

export function ProfileConfigProvider({ account, username, children }: { account: string; username: string; children: ReactNode }) {
    const main = useConfig();
    const [config, setConfig] = useState<AppConfig | null>(null);
    const [keys, setKeys] = useState<ReadonlySet<string>>(new Set());
    const [error, setError] = useState<string | null>(null);
    const [saveError, setSaveError] = useState("");
    const [saving, setSaving] = useState(false);
    const confirmed = useRef<ProfileSettings>({});
    const pending = useRef(0);
    const queue = useRef<Promise<void>>(Promise.resolve());
    const failed = useRef(false);
    const generation = useRef(0);
    const marking = useRef("");
    const [markingKey, setMarkingKey] = useState("");
    const [markMessage, setMarkMessage] = useState("");
    const language = main.config?.panel_language;
    const view = useCallback((settings: ProfileSettings): AppConfig => ({
        webhook_url: [], private_server_link: "", biome_notifier: {}, biome_counts: {},
        ...settings, roblox_username: username, panel_language: language
    }), [username, language]);
    const refreshConfig = useCallback(async () => {
        if (pending.current) return;
        const id = ++generation.current;
        try {
            const result = await window.pywebview?.api?.open_profile_config(account);
            if (id !== generation.current) return;
            if (!result) throw new Error("Profile settings bridge is unavailable.");
            const loaded = acceptProfileResponse(account, result);
            confirmed.current = loaded.config;
            setKeys(loaded.keys);
            setConfig(view(loaded.config));
            setError(null);
        } catch (err) {
            if (id === generation.current) setError(String(err));
        }
    }, [account, view]);
    useEffect(() => {
        void refreshConfig();
        return () => { generation.current++; };
    }, [refreshConfig]);
    useEffect(() => {
        const panel = window as Window & { onProfileCalibrationResult?: (result: { user_id: string; key: string; success: boolean; error?: string }) => void };
        const previous = panel.onProfileCalibrationResult;
        const receive = (result: { user_id: string; key: string; success: boolean; error?: string }) => {
            if (String(result?.user_id) !== account || !marking.current || result.key !== marking.current) return;
            marking.current = "";
            setMarkingKey("");
            setMarkMessage(result.success ? "Calibration saved for this profile." : result.error || "Profile calibration was not saved.");
            if (result.success) void refreshConfig();
        };
        panel.onProfileCalibrationResult = receive;
        return () => { if (panel.onProfileCalibrationResult === receive) panel.onProfileCalibrationResult = previous; };
    }, [account, refreshConfig]);
    const waitForSaves = useCallback(async () => {
        while (pending.current) await queue.current;
        return !failed.current && !marking.current;
    }, []);
    const markProfileCalibration = async (key: string) => {
        if (!keys.has(key) || !config || main.isMacroRunning || !await waitForSaves() || marking.current) return;
        marking.current = key;
        setMarkingKey(key);
        setMarkMessage("");
        try {
            const result = await window.pywebview?.api?.open_profile_mark_calibration(account, key);
            if (!result?.success && marking.current === key) throw new Error(result?.error || "Profile calibration could not be opened.");
        } catch (error) {
            if (marking.current === key) {
                marking.current = "";
                setMarkingKey("");
                setMarkMessage(String(error));
            }
        }
    };
    const saveConfig = (edited: AppConfig): Promise<void> => {
        if (!config || main.isMacroRunning || marking.current) return Promise.reject(new Error("Profile editing is unavailable."));
        try {
            const { changes, before } = profileEdit(config, edited, keys);
            if (!Object.keys(changes).length) return Promise.resolve();
            pending.current++;
            generation.current++;
            setSaving(true);
            setConfig(prev => prev ? { ...prev, ...applyProfileEdit(prev, before, changes) } : prev);
            const task = queue.current.then(async () => {
                const patch = applyProfileEdit(confirmed.current, before, changes);
                const result = await window.pywebview?.api?.open_profile_save_config(account, patch);
                if (!result) throw new Error("Profile settings bridge is unavailable.");
                const saved = acceptProfileResponse(account, result);
                confirmed.current = saved.config;
                setKeys(saved.keys);
            });
            queue.current = task.catch(err => {
                failed.current = true;
                setSaveError(String(err));
            }).finally(() => {
                if (--pending.current === 0) {
                    setConfig(view(confirmed.current));
                    setSaving(false);
                }
            });
            return task;
        } catch (err) {
            failed.current = true;
            setSaveError(String(err));
            return Promise.reject(err);
        }
    };
    return <ConfigContext.Provider value={{
        config, refreshConfig, waitForSaves, saveConfig,
        saveCalibration: (key, value) => config ? saveConfig({ ...config, [key]: value }) : Promise.reject(new Error("Profile settings are not loaded.")),
        isLoading: !config && !error, error,
        isMacroRunning: main.isMacroRunning, setMacroRunning: () => undefined,
        sessionDuration: 0, lastStartTime: null,
        biomeColors: main.biomeColors, biomeCatalog: main.biomeCatalog,
        profileAccount: account, profileKeys: keys, profileSaving: saving,
        profileSaveError: saveError, clearProfileSaveError: () => { failed.current = false; setSaveError(""); },
        profileMarking: markingKey, profileMarkMessage: markMessage, markProfileCalibration,
    }}>{children}</ConfigContext.Provider>;
}
