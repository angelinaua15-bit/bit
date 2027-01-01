"use client";
import { useEffect, useRef, useState, type PointerEvent, type ReactNode } from "react";
import { btc, date, dateTime, nf } from "@/lib/format";

function useWidth() {
  const ref = useRef<HTMLDivElement>(null), [w, set] = useState(0);
  useEffect(() => {
    const ro = new ResizeObserver(([e]) => set(Math.floor(e.contentRect.width)));
    if (ref.current) ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, w] as const;
}

const Tip = ({ x, w, children }: { x: number; w: number; children: ReactNode }) => (
  <div className="pointer-events-none absolute top-0 z-10 w-max max-w-60 rounded-md border border-line bg-raised px-3 py-2 text-sm shadow-lg" style={x > w / 2 ? { right: w - x + 12 } : { left: x + 12 }}>{children}</div>
);

const nice = (max: number) => { const p = 10 ** Math.floor(Math.log10(max || 1)); return [1, 2, 2.5, 5, 10].map((m) => m * p).find((v) => v >= max) ?? max; };
const axisBtc = (s: number) => (s === 0 ? "0" : new Intl.NumberFormat("uk-UA", { maximumSignificantDigits: 3, notation: s >= 1e12 ? "compact" : "standard" }).format(s / 1e8));

/** Баланс змінюється стрибком у момент блока, тому лінія східчаста. */
export function BalanceChart({ points, until }: { points: { time: number; balance: number }[]; until?: number }) {
  const [ref, w] = useWidth(), [hover, setHover] = useState<number | null>(null);
  const H = 240, L = 64, R = 12, T = 12, B = 28;
  const end = until ?? Math.floor(Date.now() / 1000), t0 = points[0]?.time ?? 0;
  const top = nice(Math.max(...points.map((p) => p.balance), 1));
  const x = (t: number) => L + ((t - t0) / Math.max(end - t0, 1)) * (w - L - R), y = (v: number) => T + (1 - v / top) * (H - T - B);
  let d = `M${x(t0)},${y(points[0]?.time === t0 && points.length > 1 && points[1].time === t0 ? 0 : points[0]?.balance ?? 0)}`;
  points.forEach((p) => { d += `H${x(p.time)}V${y(p.balance)}`; });
  d += `H${x(end)}`;
  const move = (e: PointerEvent<SVGSVGElement>) => {
    const px = e.clientX - e.currentTarget.getBoundingClientRect().left;
    let i = points.findLastIndex((p) => x(p.time) <= px);
    if (i < 0) i = 0;
    setHover(i);
  };
  const h = hover != null ? points[hover] : null;
  return (
    <div ref={ref} className="relative">
      {w > 0 && (
        <svg width={w} height={H} role="img" aria-label={`Баланс у часі: від ${date(t0)} до ${date(end)}, зараз ${btc(points.at(-1)?.balance)}`} onPointerMove={move} onPointerLeave={() => setHover(null)}>
          {[0, 0.5, 1].map((f) => <g key={f}><line x1={L} x2={w - R} y1={y(top * f)} y2={y(top * f)} stroke="var(--color-line)" /><text x={L - 8} y={y(top * f) + 4} textAnchor="end" fontSize="12" fill="var(--color-soft)">{axisBtc(top * f)}</text></g>)}
          <path d={`${d}V${y(0)}H${x(t0)}Z`} fill="var(--color-volt)" opacity=".12" />
          <path d={d} fill="none" stroke="var(--color-volt)" strokeWidth="2" strokeLinejoin="round" />
          <text x={L} y={H - 8} fontSize="12" fill="var(--color-soft)">{date(t0)}</text>
          <text x={w - R} y={H - 8} fontSize="12" textAnchor="end" fill="var(--color-soft)">{until ? date(end) : "сьогодні"}</text>
          {h && <g><line x1={x(h.time)} x2={x(h.time)} y1={T} y2={H - B} stroke="var(--color-soft)" /><circle cx={x(h.time)} cy={y(h.balance)} r="5" fill="var(--color-volt)" stroke="var(--color-surface)" strokeWidth="2" /></g>}
        </svg>
      )}
      {h && <Tip x={x(h.time)} w={w}><b className="tabular-nums">{btc(h.balance)}</b><br /><span className="text-soft">{dateTime(h.time)}</span></Tip>}
    </div>
  );
}

/** Надходження вгору, витрати вниз від спільної нульової лінії. */
export function FlowChart({ months }: { months: { month: string; received: number; spent: number; count: number }[] }) {
  const [ref, w] = useWidth(), [hover, setHover] = useState<number | null>(null);
  const filled: typeof months = [];
  if (months.length) {
    const by = new Map(months.map((m) => [m.month, m]));
    let [y, m] = months[0].month.split("-").map(Number);
    for (const last = months.at(-1)!.month; ;) {
      const k = `${y}-${String(m).padStart(2, "0")}`;
      filled.push(by.get(k) ?? { month: k, received: 0, spent: 0, count: 0 });
      if (k >= last) break;
      if (++m > 12) { m = 1; y++; }
    }
  }
  const H = 220, L = 64, R = 12, T = 8, B = 26, n = Math.max(filled.length, 1), slot = (w - L - R) / n, bar = Math.max(1, Math.min(24, slot - 2));
  const top = nice(Math.max(...filled.flatMap((f) => [f.received, f.spent]), 1)), mid = T + (H - T - B) / 2, scale = (H - T - B) / 2 / top;
  const name = (k: string) => { const s = new Date(k + "-15").toLocaleDateString("uk-UA", { month: "long", year: "numeric" }); return s; };
  const h = hover != null ? filled[hover] : null;
  const column = (x: number, v: number, up: boolean) => {
    const hgt = Math.max(v * scale, v ? 1.5 : 0), r = Math.min(4, bar / 2, hgt), e = up ? mid - 1 - hgt : mid + 1 + hgt, s = up ? mid - 1 : mid + 1, k = up ? 1 : -1;
    return hgt ? `M${x},${s}V${e + k * r}Q${x},${e} ${x + r},${e}H${x + bar - r}Q${x + bar},${e} ${x + bar},${e + k * r}V${s}Z` : "";
  };
  return (
    <div ref={ref} className="relative">
      <div className="mb-3 flex gap-5 text-sm text-soft">
        <span className="inline-flex items-center gap-2"><i className="size-2.5 rounded-sm bg-volt" />Надійшло</span>
        <span className="inline-flex items-center gap-2"><i className="size-2.5 rounded-sm bg-amber" />Витрачено</span>
      </div>
      {w > 0 && (
        <svg width={w} height={H} role="img" aria-label="Надходження та витрати за місяцями" onPointerLeave={() => setHover(null)} onPointerMove={(e) => { const i = Math.floor((e.clientX - e.currentTarget.getBoundingClientRect().left - L) / slot); setHover(i >= 0 && i < n ? i : null); }}>
          {[-1, 0, 1].map((f) => <g key={f}><line x1={L} x2={w - R} y1={mid - f * top * scale} y2={mid - f * top * scale} stroke="var(--color-line)" /><text x={L - 8} y={mid - f * top * scale + 4} textAnchor="end" fontSize="12" fill="var(--color-soft)">{axisBtc(top * Math.abs(f))}</text></g>)}
          {filled.map((f, i) => { const x = L + i * slot + (slot - bar) / 2; return <g key={f.month} opacity={hover == null || hover === i ? 1 : 0.45}><path d={column(x, f.received, true)} fill="var(--color-volt)" /><path d={column(x, f.spent, false)} fill="var(--color-amber)" /></g>; })}
          <text x={L} y={H - 6} fontSize="12" fill="var(--color-soft)">{filled[0] && name(filled[0].month)}</text>
          {filled.length > 1 && <text x={w - R} y={H - 6} fontSize="12" textAnchor="end" fill="var(--color-soft)">{name(filled.at(-1)!.month)}</text>}
        </svg>
      )}
      {h && <Tip x={L + (hover! + 0.5) * slot} w={w}><b>{name(h.month)}</b><br />Надійшло: {btc(h.received)}<br />Витрачено: {btc(h.spent)}<br /><span className="text-soft">Транзакцій: {nf.format(h.count)}</span></Tip>}
    </div>
  );
}

export function Bars({ rows, format }: { rows: { label: string; value: number; note?: string }[]; format: (v: number) => string }) {
  const max = Math.max(...rows.map((r) => r.value), 1);
  return (
    <ul className="space-y-3">
      {rows.map((r) => (
        <li key={r.label} className="text-sm" title={r.note}>
          <div className="flex justify-between gap-3"><span className="text-soft">{r.label}</span><span className="tabular-nums">{format(r.value)}</span></div>
          <div className="mt-1 h-2">{r.value > 0 && <div className="h-full rounded-r bg-volt" style={{ width: `${Math.max((r.value / max) * 100, 0.6)}%` }} />}</div>
        </li>
      ))}
    </ul>
  );
}

const HALVINGS = [{ h: 210000, t: 1354116278, r: "25" }, { h: 420000, t: 1468082773, r: "12,5" }, { h: 630000, t: 1589225023, r: "6,25" }, { h: 840000, t: 1713571767, r: "3,125" }];
const GENESIS = 1231006505;

/**
 * Лінійка епох: уся історія Bitcoin від генезис-блока, поділена халвінгами.
 * Позначки показують, коли адреса діяла, а смуга — скільки вона мовчить.
 */
export function EpochRuler({ marks = [], quiet, network = "main", caption }: { marks?: { time: number; out: boolean }[]; quiet?: [number, number] | null; network?: string; caption?: ReactNode }) {
  const [ref, w] = useWidth(), now = Math.floor(Date.now() / 1000), main = network === "main";
  const from = main ? GENESIS : Math.min(...marks.map((m) => m.time), now - 86400), H = 92, x = (t: number) => ((t - from) / Math.max(now - from, 1)) * w;
  const edges = main ? [{ t: GENESIS, r: "50" }, ...HALVINGS] : [{ t: from, r: "" }];
  return (
    <figure>
      <div ref={ref}>
        {w > 0 && (
          <svg width={w} height={H} role="img" aria-label={`Історія Bitcoin до сьогодні, поділена на епохи халвінгів. Подій адреси: ${marks.length}`}>
            {edges.map((e, i) => {
              const a = x(e.t), b = i + 1 < edges.length ? x(edges[i + 1].t) : w;
              return <g key={e.t}><rect x={a} y={26} width={Math.max(b - a - 2, 1)} height={34} fill="var(--color-brand)" opacity={main ? 0.95 - i * 0.14 : 0.6} />
                {main && b - a > 56 && <text x={a + 8} y={47} fontSize="12" fontWeight="600" fill="#fff">{e.r} BTC</text>}
                <text x={Math.min(a, w - 34)} y={80} fontSize="12" fill="var(--color-soft)">{main ? new Date(e.t * 1000).getUTCFullYear() : date(e.t)}</text></g>;
            })}
            {quiet && <g><rect x={x(quiet[0])} y={18} width={Math.max(x(quiet[1]) - x(quiet[0]), 2)} height={4} fill="var(--color-gold)" /></g>}
            {marks.map((m, i) => <line key={i} x1={x(m.time)} x2={x(m.time)} y1={m.out ? 43 : 26} y2={m.out ? 66 : 43} stroke={m.out ? "var(--color-gold)" : "#fff"} strokeWidth="2" opacity=".9" />)}
            <text x={w} y={80} fontSize="12" textAnchor="end" fill="var(--color-ice)">сьогодні</text>
          </svg>
        )}
      </div>
      {caption && <figcaption className="text-sm text-soft">{caption}</figcaption>}
    </figure>
  );
}
