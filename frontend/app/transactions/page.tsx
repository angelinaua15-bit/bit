"use client";
import Link from "next/link";
import { useApi, type Draft } from "@/lib/api";
import { btc, dateTime, short } from "@/lib/format";
import { can, useMe } from "@/components/shell";
import { TX_STATUS } from "@/components/tx-status";
import { Empty, Load, Page, Panel, Scroll, State } from "@/components/ui";

export default function Transactions() {
  const { me } = useMe(), q = useApi<Draft[]>("/transactions", { refreshInterval: 15_000 }), add = can(me, "analyst") && <Link className="btn-main" href="/transactions/new">Підготувати переказ</Link>;
  return (
    <Page title="Транзакції" intro="Платформа готує переказ, людина його затверджує, а підписує власник у своєму гаманці. Приватні ключі сюди не потрапляють." actions={add}>
      <Panel><Load q={q}>{(l) => l.length ? <Scroll><table className="tbl"><thead><tr><th>Створено</th><th>Звідки</th><th>Отримувач</th><th className="num">Сума</th><th>Стан</th></tr></thead><tbody>{l.map((t) => <tr key={t.id}><td className="whitespace-nowrap"><Link className="link" href={`/transactions/${t.id}`}>{dateTime(t.created_at)}</Link></td><td>{t.asset_label}</td><td className="hash whitespace-nowrap" title={t.destination}>{short(t.destination)}</td><td className="num">{btc(t.amount)}</td><td><State tone={TX_STATUS[t.status][0]}>{TX_STATUS[t.status][1]}</State></td></tr>)}</tbody></table></Scroll> : <Empty action={add}>Переказів ще немає.</Empty>}</Load></Panel>
    </Page>
  );
}
