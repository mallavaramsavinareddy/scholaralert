/**
 * Return a safe http/https URL string, or null for dangerous/invalid schemes
 * (javascript:, data:, file:, etc.).
 */
export function safeExternalUrl(rawUrl) {
  if (!rawUrl || typeof rawUrl !== "string") return null;
  try {
    const parsed = new URL(rawUrl.trim());
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return null;
    }
    return parsed.href;
  } catch {
    return null;
  }
}
