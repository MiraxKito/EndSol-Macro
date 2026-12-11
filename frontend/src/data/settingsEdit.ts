type Fields = Record<string, unknown>;
const isMap = (value: unknown): value is Fields => value !== null && typeof value === "object" && !Array.isArray(value);
const same = (a: unknown, b: unknown) => a === b || JSON.stringify(a) === JSON.stringify(b);

// Only compare with the view that produced this edit, not a later refresh.
export function changedSettings(view: Fields, edited: Fields) {
    const changes: Fields = {}, before: Fields = {};
    for (const [key, value] of Object.entries(edited)) {
        if (!same(view[key], value)) {
            changes[key] = value;
            if (key in view) before[key] = view[key];
        }
    }
    return { changes, before };
}

export function mergeSettingsEdit(current: unknown, before: unknown, edited: unknown): unknown {
    if (!isMap(edited) || !isMap(before)) return edited;
    const result = isMap(current) ? { ...current } : {};
    for (const key of Object.keys(before)) if (!(key in edited)) delete result[key];
    for (const [key, value] of Object.entries(edited)) {
        if (!same(before[key], value)) result[key] = mergeSettingsEdit(result[key], key in before ? before[key] : {}, value);
    }
    return result;
}
