// Shared fetch-mock helpers for the sign-in endpoint (T14b).
export function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });
}

/** `GET /api/auth/me` when login is switched off: the app runs as before, without an account menu. */
export const authOff = (): Response => jsonResponse({ username: null, role: "admin", auth: false });
