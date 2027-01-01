"use client";
import Link from "next/link";
import { useApi, type Evidence } from "@/lib/api";
import { bytes, dateTime } from "@/lib/format";
import { Empty, Load, Page, Panel, Scroll, State } from "@/components/ui";

export default function Wallets() {
  const q = useApi<{ items: Evidence[]; total: number }>("/evidence?wallets=true&limit=200"), f = useApi<{ code: string; name: string; era: string; files: string; depth: string }[]>("/wallet-formats");
  return (
    <Page title="Історичні гаманці" intro="Файли гаманців із ваших справ. Платформа визначає формат, сумісність, шифрування та цілісність, але не торкається ключів.">
      <Panel title="Знайдені гаманці"><Load q={q}>{(d) => d.items.length ? <Scroll><table className="tbl"><thead><tr><th>Файл</th><th>Формат</th><th className="num">Розмір</th><th>Стан</th><th>Прийнято</th></tr></thead><tbody>{d.items.map((e) => <tr key={e.id}><td><Link className="link break-all" href={`/evidence/${e.id}`}>{e.name}</Link></td><td>{e.title}</td><td className="num">{bytes(e.size)}</td><td>{e.verified_ok === false ? <State tone="bad">цілісність порушено</State> : <State tone="good">проаналізовано</State>}</td><td>{dateTime(e.created_at)}</td></tr>)}</tbody></table></Scroll> : <Empty action={<Link className="btn-main" href="/cases">Перейти до справ</Link>}>Гаманців ще не знайдено. Прийміть файл у справі, і він з&apos;явиться тут, якщо формат буде розпізнано.</Empty>}</Load></Panel>
      <Panel title="Які формати розпізнаються"><Load q={f}>{(l) => <Scroll><table className="tbl"><thead><tr><th>Формат</th><th>Роки</th><th>Типові файли</th><th>Що визначається</th></tr></thead><tbody>{l.map((x) => <tr key={x.code}><td className="font-medium">{x.name}</td><td className="whitespace-nowrap">{x.era}</td><td className="hash">{x.files}</td><td>{x.depth}</td></tr>)}</tbody></table></Scroll>}</Load></Panel>
    </Page>
  );
}
