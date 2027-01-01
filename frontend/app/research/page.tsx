"use client";
import Link from "next/link";
import { useState } from "react";
import { api, useApi } from "@/lib/api";
import { btc, date, dateTime, nf, short, span } from "@/lib/format";
import { Empty, Field, Form, Load, Page, Pager, Panel, Ref, Scroll, State } from "@/components/ui";

interface Item { address: string; ok: boolean; error?: string; code?: string; type: string; confirmed: number; tx_count: number | null; first_seen: number | null; last_spent: number | null; last_seen: number | null; idle_seconds: number | null; pubkey_exposed: boolean; complete: boolean }
interface Compare { items: Item[]; links: { a: string; b: string; kind: "shared_input" | "payment" }[] }
interface Lookup { id: string; kind: "address" | "tx" | "block"; query: string; note: string | null; saved: boolean; created_at: string; summary: { confirmed?: number; value?: number; tx_count?: number } }

export default function Research() {
  const [res, setRes] = useState<Compare>(), [sort, setSort] = useState<"idle_seconds" | "confirmed" | "first_seen">("idle_seconds");
  const good = res?.items.filter((i) => i.ok).sort((a, b) => sort === "first_seen" ? (a.first_seen ?? 9e15) - (b.first_seen ?? 9e15) : (b[sort] ?? -1) - (a[sort] ?? -1)) ?? [];
  const bad = res?.items.filter((i) => !i.ok) ?? [];
  return (
    <Page title="Історія та порівняння адрес" intro="Зіставте кілька адрес: коли вони з'явилися, коли востаннє витрачали кошти та чи пов'язані між собою.">
      <Panel title="Порівняння">
        <Form label="Порівняти" submit={async (f) => setRes(await api.post<Compare>("/research/compare", { addresses: String(f.get("a")).split(/[\s,;]+/).filter(Boolean) }))}>
          <Field label="Адреси" hint="До 25 адрес, кожна з нового рядка"><textarea name="a" className="field hash min-h-28" required spellCheck={false} /></Field>
        </Form>
        {res && <div className="mt-6 space-y-5">
          {good.length > 0 && <>
            <label className="flex items-center gap-3 text-sm">Сортувати<select className="field !w-auto" value={sort} onChange={(e) => setSort(e.target.value as typeof sort)}><option value="idle_seconds">за тривалістю спокою</option><option value="confirmed">за балансом</option><option value="first_seen">за першою появою</option></select></label>
            <Scroll><table className="tbl"><thead><tr><th>Адреса</th><th>Тип</th><th className="num">Баланс</th><th className="num">Транзакцій</th><th>Перша поява</th><th>Останнє витрачання</th><th>Без витрачань</th></tr></thead><tbody>{good.map((i) => <tr key={i.address}><td><Ref kind="address" id={i.address} /></td><td>{i.type}</td><td className="num">{btc(i.confirmed)}</td><td className="num">{i.tx_count == null ? "—" : nf.format(i.tx_count)}</td><td>{i.first_seen ? date(i.first_seen) : i.complete ? "немає" : "невідомо"}</td><td>{i.last_spent ? date(i.last_spent) : i.complete ? "ніколи" : "невідомо"}</td><td>{span(i.idle_seconds)}</td></tr>)}</tbody></table></Scroll>
          </>}
          {bad.map((i) => <p key={i.address}><State tone="bad"><span className="hash break-all">{i.address}</span></State> <span className="text-soft">{i.error}</span>{i.code === "scan_required" && <> <Link className="link" href={`/address/${i.address}`}>Відкрити адресу</Link></>}</p>)}
          {good.length > 1 && <div><h3>Зв&apos;язки між ними</h3>{res.links.length ? <ul className="mt-2 space-y-1">{res.links.map((l, n) => <li key={n}><span className="hash">{short(l.a)}</span> та <span className="hash">{short(l.b)}</span>: {l.kind === "payment" ? "був прямий платіж" : "спільно підписували транзакцію, тож можуть мати одного власника (припущення)"}</li>)}</ul> : <p className="text-soft">Прямих платежів чи спільних підписів між цими адресами не знайдено.</p>}</div>}
        </div>}
      </Panel>
      <History />
    </Page>
  );
}

function History() {
  const [f, setF] = useState({ q: "", kind: "", saved: false }), [offset, setOffset] = useState(0), [edit, setEdit] = useState<string | null>(null);
  const p = new URLSearchParams({ offset: String(offset), limit: "20" });
  if (f.q) p.set("q", f.q); if (f.kind) p.set("kind", f.kind); if (f.saved) p.set("saved", "true");
  const q = useApi<{ total: number; items: Lookup[] }>(`/research/lookups?${p}`, { keepPreviousData: true });
  const upd = (x: Partial<typeof f>) => { setF({ ...f, ...x }); setOffset(0); };
  return (
    <Panel title="Історія ваших досліджень">
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <input aria-label="Пошук в історії" className="field !w-64" placeholder="Адреса, txid або примітка" value={f.q} onChange={(e) => upd({ q: e.target.value })} />
        <select aria-label="Тип" className="field !w-auto" value={f.kind} onChange={(e) => upd({ kind: e.target.value })}><option value="">Усі типи</option><option value="address">Адреси</option><option value="tx">Транзакції</option><option value="block">Блоки</option></select>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={f.saved} onChange={(e) => upd({ saved: e.target.checked })} />Лише збережені</label>
      </div>
      <Load q={q}>{(d) => d.items.length ? <ul className="divide-y divide-line/60">{d.items.map((i) => (
        <li key={i.id} className="py-3">
          <div className="flex flex-wrap items-center gap-x-5 gap-y-1">
            <span className="w-24 text-sm text-soft">{{ address: "Адреса", tx: "Транзакція", block: "Блок" }[i.kind]}</span>
            <Link className="link hash min-w-0 truncate" href={`/${i.kind}/${i.query}`}>{short(i.query, 14)}</Link>
            <span className="text-sm tabular-nums">{i.summary.confirmed != null ? btc(i.summary.confirmed) : i.summary.value != null ? btc(i.summary.value) : ""}</span>
            <span className="ml-auto text-sm text-soft">{dateTime(i.created_at)}</span>
            <button className="link text-sm" onClick={async () => { await api.patch(`/research/lookups/${i.id}`, { saved: !i.saved }); void q.mutate(); }}>{i.saved ? "Прибрати зі збережених" : "Зберегти"}</button>
            <button className="link text-sm" onClick={() => setEdit(edit === i.id ? null : i.id)}>Примітка</button>
          </div>
          {edit === i.id ? <div className="mt-3 max-w-xl"><Form label="Зберегти примітку" submit={(x) => api.patch(`/research/lookups/${i.id}`, { note: x.get("note") })} onDone={() => { setEdit(null); void q.mutate(); }}><textarea aria-label="Примітка" name="note" defaultValue={i.note ?? ""} className="field min-h-20" maxLength={4000} /></Form></div> : i.note && <p className="mt-1 max-w-prose text-sm whitespace-pre-wrap text-soft">{i.note}</p>}
        </li>))}</ul> : <Empty>{f.q || f.kind || f.saved ? "За цими фільтрами нічого немає." : "Історія порожня. Знайдіть адресу, транзакцію або блок у полі вгорі."}</Empty>}</Load>
      <Pager offset={offset} limit={20} total={q.data?.total ?? 0} set={setOffset} />
    </Panel>
  );
}
