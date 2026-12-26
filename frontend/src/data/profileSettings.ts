import { changedSettings, mergeSettingsEdit } from "./settingsEdit";

export type ProfileSettings = Record<string, unknown>;
export type ProfileResponse = {
    success: boolean;
    error?: string;
    config?: ProfileSettings;
    editable_keys?: string[];
    user_id?: string;
    username?: string;
    saved?: boolean;
    missing?: boolean;
};

export function acceptProfileResponse(account: string, result: ProfileResponse) {
    if (!result.success || String(result.user_id) !== account || !result.config ||
        !Array.isArray(result.editable_keys)) {
        throw new Error(result.error || "Profile settings could not be loaded.");
    }
    const keys = new Set(result.editable_keys);
    const config = Object.fromEntries(Object.entries(result.config).filter(([key]) => keys.has(key) || key === "_calibration_reference_rect"));
    return { config, keys };
}

export function profileEdit(accountView: ProfileSettings, edited: ProfileSettings, keys: ReadonlySet<string>) {
    const { changes, before } = changedSettings(accountView, edited);
    const unknown = Object.keys(changes).filter(key => !keys.has(key));
    if (unknown.length) throw new Error("This setting belongs to the main panel.");
    return { changes, before };
}

export function applyProfileEdit(current: ProfileSettings, before: ProfileSettings, changes: ProfileSettings) {
    const merged = mergeSettingsEdit(current, before, changes) as ProfileSettings;
    return Object.fromEntries(Object.keys(changes).map(key => [key, merged[key]]));
}
