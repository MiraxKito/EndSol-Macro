// Same accepted endpoints as biome_tracker.config.is_discord_webhook_url.
export function isDiscordWebhookUrl(value: string) {
    return /^https:\/\/(?:discordapp\.com|(?:canary\.|ptb\.)?discord\.com)\/api\/(?:v[0-9]+\/)?webhooks\/[0-9]+\/(?!\.{1,2}(?:\/|\?|$))[a-zA-Z0-9_.-]+\/?(?:\?[^\s#\\]*)?$/i.test(value.trim());
}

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
    return `This looks like a Discord webhook URL. Use the ${fieldName} field for Roblox only.`;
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
