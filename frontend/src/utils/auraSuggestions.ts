export function nameKey(name: string) {
    const normalized = name.normalize("NFKC").trim().toLowerCase();
    return normalized.replace(/[^\p{L}\p{N}]+/gu, "") || normalized;
}

export function auraToken(value: string, caret: number, csv: boolean) {
    const start = csv ? value.slice(0, caret).lastIndexOf(",") + 1 : 0;
    const comma = csv ? value.indexOf(",", caret) : -1;
    const end = comma < 0 ? value.length : comma;
    const before = value.slice(0, start);
    const after = value.slice(end);
    const query = value.slice(start, end).trim();
    return { before, after, query };
}

export function matchingAuras(names: string[], token: ReturnType<typeof auraToken>, excluded: readonly string[] = []) {
    const needle = nameKey(token.query);
    const taken = new Set([...(token.before + "," + token.after).split(","), ...excluded].map(nameKey));
    const starts: string[] = [];
    const includes: string[] = [];
    for (const name of names) {
        const key = nameKey(name);
        if (!key || taken.has(key)) continue;
        if (key.startsWith(needle)) starts.push(name);
        else if (key.includes(needle) && includes.length < 8) includes.push(name);
        if (starts.length === 8) break;
    }
    return [...starts, ...includes].slice(0, 8);
}

export function completeAura(token: ReturnType<typeof auraToken>, name: string) {
    const text = (token.before ? token.before + " " : "") + name;
    return { value: text + token.after, caret: text.length };
}
