"use client";
import Link from "next/link";
import { use, useState } from "react";
import { useApi, type Block } from "@/lib/api";
import { btc, bytes, dateTime, dec, nf, SOURCE } from "@/lib/format";
import { KV, Load, Page, Pager, Panel, Ref, Scroll } from "@/components/ui";

interface Row { txid: string; coinbase: boolean; inputs: number; outputs: number; fee: number | null; value: number; vsize: number }

export default function BlockPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params), q = useApi<Block>(`/chain/block/${id}`);
  return <Load q={q}>{(b) => (
    <Page title={`Блок ${nf.format(b.height)}`} intro={`Знайдено ${dateTime(b.time)}. Джерело: ${SOURCE[b.source]}.`} actions={<>{b.previous && <Link className="btn-quiet" href={`/block/${b.height - 1}`}>Попередній</Link>}{b.next && <Link className="btn-quiet" href={`/block/${b.height + 1}`}>Наступний</Link>}</>}>
      <Panel><KV rows={[["Геш", <span key="h" className="hash break-all">{b.hash}</span>], ["Транзакцій", nf.format(b.tx_count)], ["Розмір", bytes(b.size)], ["Заповнення", `${dec((b.weight / 4e6) * 100, 1)}%`], ["Складність", dec(b.difficulty)], ["Корінь Меркла", <span key="m" className="hash break-all">{b.merkle_root}</span>], ["Nonce", <span key="n" className="hash">{b.nonce}</span>], ["Версія", <span key="v" className="hash">0x{b.version.toString(16).padStart(8, "0")}</span>]]} /></Panel>
      <Txs hash={b.hash} total={b.tx_count} />
    </Page>
  )}</Load>;
}

function Txs({ hash, total }: { hash: string; total: number }) {
  const [start, set] = useState(0), q = useApi<Row[]>(`/chain/block/${hash}/txs?start=${start}`);
  return (
    <Panel title="Транзакції блока">
      <Load q={q}>{(rows) => <Scroll><table className="tbl"><thead><tr><th>Txid</th><th className="num">Входів</th><th className="num">Виходів</th><th className="num">Сума виходів</th><th className="num">Комісія</th></tr></thead>
        <tbody>{rows.map((t) => <tr key={t.txid}><td><Ref kind="tx" id={t.txid} />{t.coinbase && <span className="ml-2 text-soft">винагорода майнера</span>}</td><td className="num">{t.inputs}</td><td className="num">{t.outputs}</td><td className="num">{btc(t.value)}</td><td className="num">{t.fee == null ? "—" : `${dec(t.fee / t.vsize)} сат/vB`}</td></tr>)}</tbody></table></Scroll>}</Load>
      <Pager offset={start} limit={25} total={total} set={set} />
    </Panel>
  );
}
