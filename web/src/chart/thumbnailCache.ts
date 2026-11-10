const cache = new Map<string, string>();
const eventName = "viqa-thumbnail";

export const thumbnailCache = {
  get: (id: string) => cache.get(id),
  set(id: string, url: string) { cache.set(id, url); window.dispatchEvent(new CustomEvent(eventName)); },
  subscribe(listener: () => void) { window.addEventListener(eventName, listener); return () => window.removeEventListener(eventName, listener); },
};
