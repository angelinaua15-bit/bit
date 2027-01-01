"use client";
import { use } from "react";
import { api, useApi, type Assumption, type Fact } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { Action, Confidence, KV, Load, Notice, Page, Panel, Scroll } from "@/components/ui";

type Section = { title: string } & ({ type: "kv"; rows: [string, string][] } | { type: "table"; columns: string[]; rows: string[][]; note: string | null } | { type: "facts"; items: Fact[] } | { type: "assumptions"; items: Assumption[] } | { type: "text"; text: string });
interface Report { id: string; kind: string; title: string; sha256: string; created_at: string; intact: boolean; content: { author: string; sections: Section[] } }

export default function ReportPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params), q = useApi<Report>(`/reports/${id}`);
  return <Load q={q}>{(r) => (
    <Page title={<span className="break-all">{r.title}</span>} back={{ href: "/reports", label: "Усі звіти" }} intro={<>Створено {dateTime(r.created_at)}, {r.content.author}.<br /><span className="hash break-all">SHA-256: {r.sha256}</span></>} actions={(["pdf", "csv", "json"] as const).map((f) => <Action key={f} className={f === "pdf" ? "btn-main" : "btn-quiet"} run={() => api.download("GET", `/reports/${id}/export?format=${f}`, `LBR-${r.kind}-${id.slice(0, 8)}.${f}`)}>{`Завантажити ${f.toUpperCase()}`}</Action>)}>
      {!r.intact && <Notice tone="bad" title="Вміст звіту не збігається з його гешем" />}
      {r.content.sections.map((s, i) => <Panel key={i} title={s.title}>{s.type === "kv" ? <KV rows={s.rows} /> : s.type === "text" ? <p>{s.text}</p> : s.type === "table" ? (s.rows.length ? <><Scroll><table className="tbl"><thead><tr>{s.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead><tbody>{s.rows.slice(0, 200).map((row, n) => <tr key={n}>{row.map((c, k) => <td key={k} className={c.length > 24 && !c.includes(" ") ? "hash break-all" : ""}>{c}</td>)}</tr>)}</tbody></table></Scroll>{s.rows.length > 200 && <p className="mt-3 text-sm text-soft">Показано 200 рядків із {s.rows.length}. Решту містять файли CSV та JSON.</p>}{s.note && <p className="mt-3 text-sm text-soft">{s.note}</p>}</> : <p className="text-soft">Записів немає.</p>) : s.items.length ? <ul className="space-y-3">{s.items.map((f, n) => <li key={n}>{f.text}{"confidence" in f && <><p className="text-sm text-soft">{f.basis}</p><Confidence level={f.confidence} /></>}{"ref" in f && f.ref && <p className="hash break-all text-soft">{f.ref}</p>}</li>)}</ul> : <p className="text-soft">Немає.</p>}</Panel>)}
    </Page>
  )}</Load>;
}
