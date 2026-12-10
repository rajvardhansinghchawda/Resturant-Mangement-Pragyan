/**
 * Where to go after login. `?next=` comes from the URL, so anyone can craft it: only a
 * path on this same site is accepted, never another origin ("//evil.test",
 * "https://...", "/\\evil.test") or a `javascript:` URL.
 */
export function safeNext(raw: string | null | undefined): string {
  if (!raw || !raw.startsWith("/") || raw.startsWith("//") || raw.startsWith("/\\")) return "/";
  if (raw === "/login" || raw.startsWith("/login?")) return "/";
  return raw;
}

/** The login URL that brings the user back to `path` afterwards. */
export function loginHref(path: string): string {
  const next = safeNext(path);
  return next === "/" ? "/login" : `/login?next=${encodeURIComponent(next)}`;
}
