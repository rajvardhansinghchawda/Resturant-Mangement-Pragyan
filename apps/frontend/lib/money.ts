/**
 * Money on the client (build plan §6.1).
 *
 * The API sends money as strings ("280.00"). The server's totals are final; the client
 * only formats them and computes a live cart *preview*. To keep that preview exact, all
 * arithmetic is done in integer paise with BigInt. Never use JS numbers for money.
 * Rounding is half-up (away from zero), matching Python's ROUND_HALF_UP on the server.
 */

export type Paise = bigint;

const DECIMAL_RE = /^(-)?(\d+)(?:\.(\d+))?$/;

/** Parse a decimal string into an integer count of `10^-scale` units, rounding half-up. */
function parseScaled(value: string, scale: number): bigint {
  const match = DECIMAL_RE.exec(value.trim());
  if (!match) throw new TypeError(`Not a decimal string: ${JSON.stringify(value)}`);
  const [, sign, whole, fraction = ""] = match;
  const kept = fraction.slice(0, scale).padEnd(scale, "0");
  let units = BigInt(whole!) * 10n ** BigInt(scale) + BigInt(kept || "0");
  const nextDigit = fraction.charCodeAt(scale) - 48; // NaN when absent
  if (nextDigit >= 5) units += 1n;
  return sign ? -units : units;
}

export function parseMoney(value: string): Paise {
  return parseScaled(value, 2);
}

/** Paise -> API string with two decimals ("1840.50"). */
export function toMoneyString(paise: Paise): string {
  const negative = paise < 0n;
  const abs = negative ? -paise : paise;
  const rupees = abs / 100n;
  const rest = (abs % 100n).toString().padStart(2, "0");
  return `${negative ? "-" : ""}${rupees}.${rest}`;
}

function groupIndian(digits: string): string {
  if (digits.length <= 3) return digits;
  let head = digits.slice(0, -3);
  const tail = digits.slice(-3);
  const pairs: string[] = [];
  while (head.length > 2) {
    pairs.unshift(head.slice(-2));
    head = head.slice(0, -2);
  }
  if (head) pairs.unshift(head);
  return [...pairs, tail].join(",");
}

/** Display: ₹1,23,456.00 (negative: -₹1,234.50). Accepts an API string or paise. */
export function formatINR(value: string | Paise, { symbol = true } = {}): string {
  const paise = typeof value === "bigint" ? value : parseMoney(value);
  const [whole, fraction] = toMoneyString(paise < 0n ? -paise : paise).split(".");
  return `${paise < 0n ? "-" : ""}${symbol ? "₹" : ""}${groupIndian(whole!)}.${fraction}`;
}

export function addMoney(...values: string[]): string {
  return toMoneyString(values.reduce((sum, v) => sum + parseMoney(v), 0n));
}

/** unit price x quantity (quantity up to 3 decimals, e.g. 0.500 kg), rounded half-up. */
export function lineAmount(unitPrice: string, quantity: string): string {
  const paise = parseMoney(unitPrice);
  const milli = parseScaled(quantity, 3);
  const product = paise * milli; // paise * 1000
  const negative = product < 0n;
  const abs = negative ? -product : product;
  let result = abs / 1000n;
  if (abs % 1000n >= 500n) result += 1n;
  return toMoneyString(negative ? -result : result);
}
