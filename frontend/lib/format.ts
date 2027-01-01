export const nf = new Intl.NumberFormat("uk-UA");
const d = new Intl.DateTimeFormat("uk-UA", { day: "numeric", month: "short", year: "numeric" });
const dt = new Intl.DateTimeFormat("uk-UA", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });

const toDate = (t: number | string) => new Date(typeof t === "number" ? t * 1000 : t);
export const date = (t: number | string | null | undefined) => (t ? d.format(toDate(t)) : "—");
export const dateTime = (t: number | string | null | undefined) => (t ? dt.format(toDate(t)) : "—");

export function btc(sats: number | null | undefined, sign = false): string {
  if (sats == null) return "невідомо";
  const s = Math.abs(sats);
  const whole = nf.format(Math.floor(s / 1e8));
  const frac = String(s % 1e8).padStart(8, "0").replace(/0+$/, "");
  return `${sats < 0 ? "−" : sign && sats > 0 ? "+" : ""}${whole}${frac ? "," + frac : ""} BTC`;
}

export function plural(n: number, one: string, few: string, many: string) {
  const a = Math.abs(n) % 10, b = Math.abs(n) % 100;
  return a === 1 && b !== 11 ? one : a >= 2 && a <= 4 && (b < 12 || b > 14) ? few : many;
}
export const count = (n: number, one: string, few: string, many: string) => `${nf.format(n)} ${plural(n, one, few, many)}`;

export function span(seconds: number | null | undefined): string {
  if (seconds == null) return "—";
  const y = Math.floor(seconds / 31557600), days = Math.floor(seconds / 86400);
  if (y >= 1) {
    const m = Math.floor((seconds % 31557600) / 2629800);
    return count(y, "рік", "роки", "років") + (m ? ` ${m} міс.` : "");
  }
  return days < 1 ? "менше доби" : count(days, "день", "дні", "днів");
}

export function ago(t: number | string): string {
  const s = Math.max(0, Date.now() / 1000 - toDate(t).getTime() / 1000);
  if (s < 60) return "щойно";
  if (s < 3600) return `${Math.floor(s / 60)} хв тому`;
  if (s < 86400) return `${Math.floor(s / 3600)} год тому`;
  return `${span(s)} тому`;
}

export function bytes(n: number): string {
  for (const [u, v] of [["ГБ", 1 << 30], ["МБ", 1 << 20], ["КБ", 1 << 10]] as const) if (n >= v) return `${nf.format(Math.round((n / v) * 10) / 10)} ${u}`;
  return `${n} Б`;
}
export const short = (s: string, n = 8) => (s.length <= n * 2 + 1 ? s : `${s.slice(0, n)}…${s.slice(-n)}`);
export const dec = (n: number | null | undefined, max = 2) => (n == null ? "—" : new Intl.NumberFormat("uk-UA", { maximumFractionDigits: max }).format(n));

export const SOURCE: Record<string, string> = { core: "Bitcoin Core", esplora: "Esplora API" };
export const NETWORK: Record<string, string> = { main: "основна мережа", test: "testnet", signet: "signet", regtest: "regtest" };
