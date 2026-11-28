/**
 * Integer-only money utilities (cents <-> USD display).
 * Never uses floating-point arithmetic for currency values.
 */

export function formatCents(cents) {
  if (cents === null || cents === undefined || cents === '') return '—';
  let n;
  try {
    n = BigInt(cents);
  } catch {
    return '—';
  }
  const negative = n < 0n;
  const abs = negative ? -n : n;
  const dollars = abs / 100n;
  const rem = abs % 100n;
  const dollarsStr = dollars.toString().replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  const centsStr = rem.toString().padStart(2, '0');
  return `${negative ? '-' : ''}$${dollarsStr}.${centsStr}`;
}

/**
 * Convert a dollar string (e.g. "40000", "40,000.50") to integer cents.
 * Returns integer Number or throws Error on invalid input.
 */
export function dollarsToCents(raw) {
  const cleaned = String(raw ?? '').trim().replace(/[$,\s]/g, '');
  if (!cleaned) {
    throw new Error('Amount is required.');
  }
  const match = /^(\d+)(?:\.(\d{1,2}))?$/.exec(cleaned);
  if (!match) {
    throw new Error('Enter a valid positive dollar amount (up to 2 decimal places).');
  }
  const whole = parseInt(match[1], 10);
  const frac = (match[2] || '').padEnd(2, '0');
  const cents = whole * 100 + parseInt(frac, 10);
  if (cents <= 0) {
    throw new Error('Amount must be greater than $0.00.');
  }
  return cents;
}

export function similarityToBps(similarity) {
  if (similarity === null || similarity === undefined) return 0;
  const bps = Math.round(Number(similarity) * 10000);
  return Math.max(0, Math.min(10000, bps));
}
