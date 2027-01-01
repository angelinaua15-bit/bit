"use client";
import Link from "next/link";
import { use } from "react";
import { useApi, type Assumption, type Fact, type Tx } from "@/lib/api";
import { btc, count, dateTime, dec, nf, SOURCE } from "@/lib/format";
import { FlowGraph, type Graph } from "@/components/graph";
import { ResearchActions } from "@/components/report-button";
import { Claims, KV, Load, Page, Panel, Ref, Scroll, State } from "@/components/ui";

interface Data { tx: Tx; analysis: { facts: Fact[]; assumptions: Assumption[]; tags: string[]; likely_change: number | null; vsize: number; fee_rate: number | null; total_in: number | null; total_out: number; confirmations: number; rbf: boolean; segwit: boolean; coinbase: boolean }; outspends: { items: { spent: boolean; txid: string | null }[]; spender_known: boolean } | null }

export default function TxPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params), q = useApi<Data>(`/chain/tx/${id}`), graph = useApi<Graph>(q.data ? `/chain/tx/${id}/graph` : null);
  return <Load q={q}>{({ tx, analysis: a, outspends }) => (
    <Page title="Транзакція" intro={<span className="hash break-all">{tx.txid}</span>} actions={<ResearchActions kind="tx" id={tx.txid} />}>
      <Panel><KV rows={[
        ["Стан", tx.status.confirmed ? <State key="s" tone="good">{count(a.confirmations, "підтвердження", "підтвердження", "підтверджень")}</State> : <State key="s" tone="warn">Очікує в mempool</State>],
        ["Блок", tx.status.height != null ? <Link key="b" className="link" href={`/block/${tx.status.height}`}>{nf.format(tx.status.height)}, {dateTime(tx.status.time)}</Link> : "—"],
        ["Передано", btc(a.total_out)], ["Комісія", tx.fee == null ? (a.coinbase ? "немає: винагорода майнера" : "невідомо") : `${nf.format(tx.fee)} сат, ${dec(a.fee_rate)} сат/vB`],
        ["Розмір", `${nf.format(a.vsize)} vB${a.segwit ? ", SegWit" : ""}`], ["Джерело даних", SOURCE[tx.source]]]} /></Panel>
      <Claims facts={a.facts} assumptions={a.assumptions} />
      <Panel title="Звідки прийшли й куди пішли монети"><Load q={graph} label="Будуємо зв'язки">{(g) => <FlowGraph g={g} />}</Load></Panel>
      <div className="grid gap-4 xl:grid-cols-2">
        <Panel title={count(tx.vin.length, "вхід", "входи", "входів")}><Scroll><table className="tbl"><thead><tr><th>Адреса</th><th>Джерело</th><th className="num">Сума</th></tr></thead><tbody>{tx.vin.slice(0, 200).map((i, n) => <tr key={n}><td>{i.coinbase ? "Нові монети" : i.prevout?.address ? <Ref kind="address" id={i.prevout.address} /> : i.prevout?.type === "p2pk" ? "Публічний ключ (P2PK)" : "невідомо"}</td><td>{i.txid && <Ref kind="tx" id={i.txid} />}</td><td className="num">{i.coinbase ? "" : btc(i.prevout?.value)}</td></tr>)}</tbody></table></Scroll></Panel>
        <Panel title={count(tx.vout.length, "вихід", "виходи", "виходів")}><Scroll><table className="tbl"><thead><tr><th>Адреса</th><th>Стан</th><th className="num">Сума</th></tr></thead><tbody>{tx.vout.slice(0, 200).map((o, n) => {
          const s = outspends?.items[n];
          return <tr key={n}><td>{o.address ? <Ref kind="address" id={o.address} /> : o.type_name}{a.likely_change === n && <span className="ml-2 text-gold">ймовірна решта</span>}</td><td>{o.type === "op_return" ? "дані" : !s ? "невідомо" : s.spent ? (s.txid ? <Link className="link" href={`/tx/${s.txid}`}>витрачено</Link> : "витрачено") : <span className="text-good">не витрачено</span>}</td><td className="num">{btc(o.value)}</td></tr>;
        })}</tbody></table></Scroll></Panel>
      </div>
      {(tx.vin.length > 200 || tx.vout.length > 200) && <p className="text-sm text-soft">Показано перші 200 рядків. Повний перелік містить звіт.</p>}
    </Page>
  )}</Load>;
}
