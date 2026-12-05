/** Dollars, with more decimals for tiny amounts. */
export function money(v: number): string {
  if (v === 0) return '$0';
  if (v < 0.01) return `$${v.toFixed(4)}`;
  if (v < 100) return `$${v.toFixed(2)}`;
  return `$${Math.round(v).toLocaleString()}`;
}

/** 950, 1.2k, 34k, 5.6M. */
export function compact(v: number): string {
  if (v < 1000) return String(Math.round(v));
  if (v < 1_000_000) return `${+(v / 1000).toFixed(v < 10_000 ? 1 : 0)}k`;
  return `${+(v / 1_000_000).toFixed(1)}M`;
}
