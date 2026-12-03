const WEBHOOK_PATTERNS = [
    /discord\.com\/api\/webhooks/i,
    /discordapp\.com\/api\/webhooks/i,
    /discord\.com\/api\//i,
];

export function looksLikeWebhookUrl(value: string): boolean {
    if (!value || value.trim().length === 0) return false;
    return WEBHOOK_PATTERNS.some((pattern) => pattern.test(value));
}

export function getWebhookWarning(value: string, fieldName: string): string | null {
    if (!looksLikeWebhookUrl(value)) return null;
    return `This look like a Discord webhook URL! This field is for your ${fieldName}, not your webhook link (son im crine)`;
}

export function updateWebhookJoinRestriction(restricted: string[], url: string, rareOnly: boolean): string[] {
    const key = url.trim();
    if (!key) return restricted;
    return rareOnly ? [...new Set([...restricted, key])] : restricted.filter(value => value !== key);
}

export function moveWebhookJoinRestriction(restricted: string[], previous: string, next: string, otherUrls: string[]): string[] {
    const oldKey = previous.trim();
    if (!restricted.includes(oldKey) || oldKey === next.trim()) return restricted;
    const remaining = otherUrls.some(url => url.trim() === oldKey)
        ? restricted : updateWebhookJoinRestriction(restricted, oldKey, false);
    return updateWebhookJoinRestriction(remaining, next, true);
}
