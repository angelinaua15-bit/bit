"use client";
import Link from "next/link";
import { use, useEffect, useState } from "react";
import { api, useApi, type AddressAnalysis, type AddressInfo, type Entry } from "@/lib/api";
import { btc, count, date, dateTime, dec, nf, SOURCE, span } from "@/lib/format";
import { BalanceChart, Bars, EpochRuler, FlowChart } from "@/components/charts";
import { ResearchActions } from "@/components/report-button";
import { can, useMe, useStatus } from "@/components/shell";
import { Action, Claims, Copy, Empty, KV, Load, Loading, Notice, Page, Pager, Panel, Ref, Scroll, State, Tabs } from "@/components/ui";

interface Utxos { items: { txid: string; vout: number; value: number; height: number | null; time: number | null; confirmed: boolean; uneconomic: boolean }[]; total: number; count: number; ages: { label: string; value: number; count: number }[]; fee_rate: number; uneconomic_count: number; uneconomic_value: number; sweep_cost: number | null }

function Scan({ address, done }: { address: string; done: () => void }) {
  const { me } = useMe(), status = useStatus(), [job, setJob] = useState<string | null>(null);
  const q = useApi<{ status: string; error: string | null; started_at: string | null }>(job && `/jobs/${job}`, { refreshInterval: (d) => (d && ["done", "failed"].includes(d.status) ? 0 : 1500) });
  useEffect(() => { if (q.data?.status === "done") done(); }, [q.data?.status, done]);
  if (job && q.data?.status !== "failed") return <Loading label="Вузол переглядає ланцюг. В основній мережі це може тривати кілька хвилин, сторінку можна закрити" />;
  return <Notice title="Цю адресу ще не сканували" action={can(me, "analyst") && <Action className="btn-main" disabled={!status.data?.core.ok} run={async () => setJob((await api.post<{ id: string }>(`/chain/address/${address}/scan`)).id)}>Сканувати власним вузлом</Action>}>
    {q.data?.error ?? "Платформа працює лише з вашим вузлом Bitcoin Core і не передає адресу стороннім сервісам. Вузол має переглянути набір UTXO та індекс блоків."}
  </Notice>;
}

export default function AddressPage({ params }: { params: Promise<{ id: string }> }) {
  const id = decodeURIComponent(use(params).id), { me } = useMe(), net = useStatus().data?.network ?? "main", [tab, setTab] = useState<"txs" | "utxo" | "peers">("txs");
  const info = useApi<AddressInfo>(`/chain/address/${id}`), an = useApi<AddressAnalysis>(info.data ? `/chain/address/${id}/analysis` : null), txs = useApi<{ items: Entry[] }>(info.data ? `/chain/address/${id}/txs?limit=200` : null);
  const refresh = () => { void info.mutate(); void an.mutate(); void txs.mutate(); };
  if (info.error?.code === "scan_required") return <Page title="Адреса" intro={<span className="hash break-all">{id}</span>}><Scan address={id} done={refresh} /></Page>;
  return <Load q={info}>{(i) => (
    <Page title="Адреса" intro={<span className="flex flex-wrap items-center gap-3"><span className="hash break-all">{id}</span><Copy text={id} /></span>} actions={<>{can(me, "analyst") && <Link className="btn-quiet" href={`/assets?add=${id}`}>Додати в активи</Link>}<ResearchActions kind="address" id={id} /></>}>
      <Panel>
        <div className="flex flex-wrap items-end justify-between gap-x-10 gap-y-4">
          <div><p className="text-soft">Підтверджений баланс</p><p className="font-display text-3xl font-medium tabular-nums sm:text-4xl">{btc(i.confirmed)}</p>{i.unconfirmed !== 0 && <p className="text-sm text-gold">{btc(i.unconfirmed, true)} ще не підтверджено</p>}</div>
          <p className="max-w-sm text-sm text-soft">{i.type_name}, {SOURCE[i.source]}{i.host && ` (${i.host})`}, висота {nf.format(i.height)}.{i.scanned_at && <> Скановано {dateTime(i.scanned_at)}.</>}</p>
        </div>
        <div className="mt-6">{an.data && <EpochRuler network={net} marks={(txs.data?.items ?? []).filter((t) => t.time).map((t) => ({ time: t.time!, out: t.direction === "out" }))}
          quiet={an.data.stats.idle_seconds && an.data.stats.idle_seconds > 86400 * 30 ? [Date.now() / 1000 - an.data.stats.idle_seconds, Date.now() / 1000] : null}
          caption={<>Білі позначки: надходження. Золоті: витрачання.{an.data.stats.idle_seconds != null && an.data.stats.idle_seconds > 86400 * 30 && <> Золота смуга: {span(an.data.stats.idle_seconds)} без витрачань.</>}</>} />}</div>
        <dl className="mt-5 grid grid-cols-2 gap-x-6 gap-y-5 border-t border-line pt-5 md:grid-cols-4">
          {([["Отримано всього", btc(i.received)], ["Витрачено всього", btc(i.sent)], ["Транзакцій", i.tx_count == null ? "невідомо" : nf.format(i.tx_count)], ["Перша поява", an.data ? (an.data.stats.first_seen ? date(an.data.stats.first_seen.time) : "невідомо") : "…"]] as const).map(([k, v]) => <div key={k}><dt className="text-sm text-soft">{k}</dt><dd className="mt-0.5 text-lg font-semibold tabular-nums">{v}</dd></div>)}
        </dl>
      </Panel>
      <Load q={an} label="Аналізуємо історію">{(a) => (
        <>
          {!a.complete && <Notice tone="warn" title={`Завантажено ${nf.format(a.loaded)} найновіших транзакцій із ${nf.format(a.total)}`}>Графік балансу й дату першої появи для неповної історії не показуємо, щоб не вводити в оману. Ліміт змінює MAX_HISTORY_TXS.</Notice>}
          <Claims facts={a.facts} assumptions={a.assumptions} />
          {a.series.length > 0 && <Panel title="Баланс у часі"><BalanceChart points={a.series} /></Panel>}
          {a.months.length > 0 && <Panel title="Рух коштів за місяцями"><FlowChart months={a.months} /></Panel>}
        </>
      )}</Load>
      <Panel>
        <Tabs value={tab} set={setTab} items={[["txs", "Транзакції"], ["utxo", "Невитрачені виходи"], ["peers", "Зв'язки"]]} />
        <div className="pt-4">{tab === "txs" ? <Txs id={id} /> : tab === "utxo" ? <UtxoTab id={id} /> : <Load q={an}>{(a) => <Peers a={a} />}</Load>}</div>
      </Panel>
    </Page>
  )}</Load>;
}

function Txs({ id }: { id: string }) {
  const [f, setF] = useState({ direction: "", min: "", since: "", until: "" }), [offset, setOffset] = useState(0);
  const p = new URLSearchParams();
  if (f.direction) p.set("direction", f.direction);
  const min = Number(f.min.replace(",", "."));
  if (min > 0) p.set("min_sats", String(Math.round(min * 1e8)));
  if (f.since) p.set("since", new Date(f.since).toISOString());
  if (f.until) p.set("until", new Date(new Date(f.until).getTime() + 86400000).toISOString());
  const q = useApi<{ items: Entry[]; matched: number; loaded: number; total: number; complete: boolean }>(`/chain/address/${id}/txs?${p}&limit=25&offset=${offset}`, { keepPreviousData: true });
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => { setF({ ...f, [k]: e.target.value }); setOffset(0); };
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3 text-sm">
        <label>Напрям<select className="field mt-1 block" value={f.direction} onChange={set("direction")}><option value="">Усі</option><option value="in">Надходження</option><option value="out">Витрачання</option></select></label>
        <label>Від суми, BTC<input className="field mt-1 block !w-32" inputMode="decimal" value={f.min} onChange={set("min")} /></label>
        <label>З дати<input className="field mt-1 block" type="date" value={f.since} onChange={set("since")} /></label>
        <label>До дати<input className="field mt-1 block" type="date" value={f.until} onChange={set("until")} /></label>
        <Action run={() => api.download("GET", `/chain/address/${id}/txs.csv?${p}`, `${id}.csv`)}>Завантажити CSV</Action>
      </div>
      <Load q={q}>{(d) => d.items.length ? <>
        <Scroll><table className="tbl"><thead><tr><th>Дата</th><th>Txid</th><th className="num">Блок</th><th className="num">Зміна балансу</th></tr></thead>
          <tbody>{d.items.map((t) => <tr key={t.txid}><td className="whitespace-nowrap">{t.confirmed ? dateTime(t.time) : "очікує"}</td><td><Ref kind="tx" id={t.txid} />{t.coinbase && <span className="ml-2 text-soft">майнінг</span>}</td><td className="num">{t.height != null ? nf.format(t.height) : "—"}</td><td className={`num font-medium ${t.delta < 0 ? "text-gold" : ""}`}>{btc(t.delta, true)}</td></tr>)}</tbody></table></Scroll>
        <Pager offset={offset} limit={25} total={d.matched} set={setOffset} />
      </> : <Empty>{d.loaded ? "Жодна транзакція не відповідає фільтрам." : "Ця адреса ще не з'являлася в блокчейні."}</Empty>}</Load>
    </div>
  );
}

function UtxoTab({ id }: { id: string }) {
  const q = useApi<Utxos>(`/chain/address/${id}/utxos`), [n, setN] = useState(0);
  return <Load q={q}>{(u) => u.count ? (
    <div className="space-y-6">
      <div className="grid gap-8 lg:grid-cols-2">
        <div><h3 className="mb-3">Вік невитрачених монет</h3><Bars rows={u.ages.map((a) => ({ label: a.label, value: a.value, note: count(a.count, "вихід", "виходи", "виходів") }))} format={(v) => btc(v)} /></div>
        <KV rows={[["Виходів", nf.format(u.count)], ["Разом", btc(u.total)], ["Вартість переказу всіх", u.sweep_cost == null ? "не рахуємо для цього типу адреси" : `близько ${nf.format(u.sweep_cost)} сат за ${dec(u.fee_rate)} сат/vB`], ["Невигідні для витрачання", u.uneconomic_count ? `${u.uneconomic_count}, разом ${btc(u.uneconomic_value)}` : "немає"]]} />
      </div>
      <Scroll><table className="tbl"><thead><tr><th>Вихід</th><th>Отримано</th><th className="num">Блок</th><th className="num">Сума</th><th>Примітка</th></tr></thead><tbody>{u.items.slice(n, n + 25).map((x) => <tr key={x.txid + x.vout}><td><Ref kind="tx" id={x.txid} /><span className="hash">:{x.vout}</span></td><td>{dateTime(x.time)}</td><td className="num">{x.height != null ? nf.format(x.height) : "очікує"}</td><td className="num">{btc(x.value)}</td><td>{x.uneconomic && <State tone="warn">комісія більша за суму</State>}</td></tr>)}</tbody></table></Scroll>
      <Pager offset={n} limit={25} total={u.items.length} set={setN} />
    </div>
  ) : <Empty>Невитрачених виходів немає.</Empty>}</Load>;
}

function Peers({ a }: { a: AddressAnalysis }) {
  return (
    <div className="grid gap-8 lg:grid-cols-2">
      <div className="min-w-0"><h3 className="mb-2">Контрагенти</h3>{a.counterparties.length ? <Scroll><table className="tbl"><thead><tr><th>Адреса</th><th className="num">Від неї</th><th className="num">До неї</th></tr></thead><tbody>{a.counterparties.map((c) => <tr key={c.address}><td><Ref kind="address" id={c.address} /></td><td className="num">{btc(c.in)}</td><td className="num">{btc(c.out)}</td></tr>)}</tbody></table></Scroll> : <Empty>Контрагентів із відомими адресами немає.</Empty>}<p className="mt-3 text-sm text-soft">Якщо вхідних адрес кілька, надходження між ними розділено порівну: точного розподілу блокчейн не містить.</p></div>
      <div className="min-w-0"><h3 className="mb-2">Можливо, той самий власник</h3>{a.cluster.length ? <ul className="space-y-2">{a.cluster.map((c) => <li key={c.address} className="flex justify-between gap-4"><Ref kind="address" id={c.address} /><span className="text-sm text-soft">{count(c.shared_txs, "спільна транзакція", "спільні транзакції", "спільних транзакцій")}</span></li>)}</ul> : <Empty>Ця адреса не підписувала транзакцій разом з іншими.</Empty>}<p className="mt-3 text-sm text-soft">Це припущення за спільними входами, а не доказ.</p></div>
    </div>
  );
}
