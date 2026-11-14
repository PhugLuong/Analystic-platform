const cache = new Map<string, string>();
const eventName = "viqa-thumbnail";

// Every session numbers its results from kq_1, so callers key thumbnails as `${sessionId}/${resultId}`.
export const thumbnailCache = {
  get: (key: string) => cache.get(key),
  set(key: string, url: string) { cache.set(key, url); window.dispatchEvent(new CustomEvent(eventName)); },
  clear() { cache.clear(); window.dispatchEvent(new CustomEvent(eventName)); },
  subscribe(listener: () => void) { window.addEventListener(eventName, listener); return () => window.removeEventListener(eventName, listener); },
};
