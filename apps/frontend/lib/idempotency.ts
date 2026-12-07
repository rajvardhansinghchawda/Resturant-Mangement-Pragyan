/**
 * Idempotency keys (build plan §6.2).
 *
 * Create the key when the user STARTS an action (e.g. opens the payment modal), keep it
 * for every retry of that action, and drop it only when the action succeeds or the user
 * abandons it. A new key per HTTP attempt would defeat the point.
 */
export function newIdempotencyKey(): string {
  return crypto.randomUUID();
}
