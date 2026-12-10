/**
 * Permission checks in the UI (build plan §3; PRD §8.3).
 *
 * The permission codes come from GET /auth/me, which reads the tenant's roles table, so
 * the UI never hard-codes "a cashier can do X". These checks only decide what to SHOW;
 * the API checks every request again and answers 403 when the user lacks the code.
 */

export type PermissionSet = ReadonlySet<string>;

export function permissionSet(codes: readonly string[]): PermissionSet {
  return new Set(codes);
}

/** True when the user holds at least one of `anyOf`. `null` / empty = everyone signed in. */
export function canAny(perms: PermissionSet, anyOf: readonly string[] | null | undefined): boolean {
  if (!anyOf || anyOf.length === 0) return true;
  return anyOf.some((code) => perms.has(code));
}
