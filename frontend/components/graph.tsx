"use client";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { btc, count, short } from "@/lib/format";

export interface Graph { nodes: { id: string; kind: "tx" | "coinbase" | "utxo" | "spent_unknown"; role: "in" | "center" | "out"; value: number; address?: string | null }[]; edges: { from: string; to: string; value: number; address: string | null }[]; hidden: { in: number; out: number }; spender_known: boolean }

/** Потік монет зліва направо; товщина стрічки пропорційна сумі. */
export function FlowGraph({ g }: { g: Graph }) {
  const ref = useRef<HTMLDivElement>(null), [w, setW] = useState(0), router = useRouter();
  useEffect(() => { const ro = new ResizeObserver(([e]) => setW(Math.max(620, Math.floor(e.contentRect.width)))); if (ref.current) ro.observe(ref.current); return () => ro.disconnect(); }, []);
  const ins = g.nodes.filter((n) => n.role === "in"), outs = g.nodes.filter((n) => n.role === "out"), center = g.nodes.find((n) => n.role === "center")!;
  const rowH = 46, H = Math.max(ins.length, outs.length, 2) * rowH + 24, box = 190, cw = 130, cx = w / 2, cy = H / 2;
  const y = (i: number, n: number) => H / 2 + (i - (n - 1) / 2) * rowH;
  const sum = (ns: typeof ins) => Math.max(ns.reduce((a, n) => a + n.value, 0), 1);
  const ribbon = (ns: typeof ins, left: boolean) => {
    const total = sum(ns), span = Math.min(H - 40, 120);
    let acc = cy - span / 2;
    return ns.map((n, i) => {
      const t = Math.max((n.value / total) * span, 1.5), ny = y(i, ns.length), y1 = acc + t / 2;
      acc += (n.value / total) * span;
      const [xa, xb] = left ? [box, cx - cw / 2] : [cx + cw / 2, w - box], mx = (xa + xb) / 2, [a, b] = left ? [ny, y1] : [y1, ny];
      return <path key={n.id} d={`M${xa},${a}C${mx},${a} ${mx},${b} ${xb},${b}`} fill="none" stroke="var(--color-volt)" strokeOpacity=".35" strokeWidth={Math.min(t, rowH - 10)} />;
    });
  };
  const node = (n: (typeof ins)[number], i: number, total: number, left: boolean) => {
    const ny = y(i, total), go = n.kind === "tx", x = left ? 0 : w - box;
    const label = n.kind === "coinbase" ? "Нові монети" : n.kind === "utxo" ? "Не витрачено" : n.kind === "spent_unknown" ? "Витрачено" : short(n.id, 7);
    return (
      <g key={n.id} transform={`translate(${x},${ny - 19})`} role={go ? "link" : undefined} tabIndex={go ? 0 : undefined} className={go ? "cursor-pointer" : ""} aria-label={`${label}, ${btc(n.value)}`} onClick={() => go && router.push(`/tx/${n.id}`)} onKeyDown={(e) => go && e.key === "Enter" && router.push(`/tx/${n.id}`)}>
        <title>{n.kind === "tx" ? n.id : n.address ?? label}</title>
        <rect width={box} height="38" rx="5" fill="var(--color-raised)" stroke={n.kind === "utxo" ? "var(--color-good)" : "var(--color-line)"} />
        <text x="10" y="16" fontSize="12" fontFamily={go ? "var(--font-mono)" : undefined} fill={go ? "#a3adff" : "var(--color-ice)"}>{label}</text>
        <text x="10" y="31" fontSize="12" fill="var(--color-soft)">{btc(n.value)}</text>
      </g>
    );
  };
  return (
    <div>
      <div ref={ref} className="overflow-x-auto">{w > 0 && <svg width={w} height={H} role="group" aria-label="Зв'язки транзакції">
        {ribbon(ins, true)}{ribbon(outs, false)}
        <rect x={cx - cw / 2} y={cy - 64} width={cw} height="128" rx="6" fill="var(--color-brand)" />
        <text x={cx} y={cy - 4} textAnchor="middle" fontSize="13" fontWeight="600" fill="#fff">Ця транзакція</text>
        <text x={cx} y={cy + 16} textAnchor="middle" fontSize="12" fill="#fff">{btc(center.value)}</text>
        {ins.map((n, i) => node(n, i, ins.length, true))}{outs.map((n, i) => node(n, i, outs.length, false))}
      </svg>}</div>
      {(g.hidden.in > 0 || g.hidden.out > 0) && <p className="mt-3 text-sm text-soft">Показано найбільші. Приховано: {count(g.hidden.in, "вхід", "входи", "входів")}, {count(g.hidden.out, "вихід", "виходи", "виходів")}.</p>}
      {!g.spender_known && <p className="mt-3 text-sm text-soft">Власний вузол знає, чи витрачено вихід, але не показує, якою транзакцією. Підключіть Esplora, щоб іти далі ланцюгом.</p>}
    </div>
  );
}
