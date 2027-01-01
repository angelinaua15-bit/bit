"use client";
import Link from "next/link";
import { useApi, type Overview, type Status } from "@/lib/api";
import { ago, dateTime, dec, nf, short, SOURCE } from "@/lib/format";
import { EpochRuler } from "@/components/charts";
import { useStatus } from "@/components/shell";
import { Empty, KV, Load, Page, Panel, Scroll, State } from "@/components/ui";

interface Counts { assets: number; assets_verified: number; cases_open: number; evidence: number; wallets: number; tx_pending: number; jobs_active: number }
interface Lookup { id: string; kind: "address" | "tx" | "block"; query: string; created_at: string }

function nextHalving(h: number) { const at = Math.ceil((h + 1) / 210000) * 210000; return { at, left: at - h }; }

const service = (name: string, s: Status["core"]) => [name, s.ok ? <State key={name} tone="good">працює{s.ms != null && `, ${s.ms} мс`}</State> : s.ok === null ? <State key={name} tone="mute">{s.error}</State> : <State key={name} tone="bad">{s.error}</State>] as [string, React.ReactNode];

export default function Home() {
  const chain = useApi<Overview>("/chain/overview", { refreshInterval: 15_000 }), counts = useApi<Counts>("/counts", { refreshInterval: 30_000 });
  const lookups = useApi<{ items: Lookup[] }>("/research/lookups?limit=6"), status = useStatus(), net = status.data?.network ?? "main";
  return (
    <Page title="Огляд мережі та роботи">
      <Panel>
        <Load q={chain} label="Запитуємо блокчейн">{(c) => {
          const n = nextHalving(c.height);
          return (
            <div className="space-y-6">
              <div className="flex flex-wrap items-end justify-between gap-x-10 gap-y-4">
                <div><p className="text-soft">Остання висота</p><p className="font-display text-4xl font-medium tabular-nums sm:text-5xl">{nf.format(c.height)}</p></div>
                <p className="max-w-sm text-soft">Блок знайдено {ago(c.blocks[0].time)}.{net === "main" && <> До наступного халвінгу на висоті {nf.format(n.at)} лишилося {nf.format(n.left)} блоків.</>} Джерело: {SOURCE[c.source]}.</p>
              </div>
              {net === "main" && <EpochRuler />}
              <dl className="grid grid-cols-2 gap-x-6 gap-y-5 border-t border-line pt-5 md:grid-cols-4">
                {[["Черга mempool", `${nf.format(c.mempool.count)} тр.`, `${dec(c.mempool.vsize / 1e6)} МвБ`], ["Швидке підтвердження", c.fees.fast != null ? `${dec(c.fees.fast)} сат/vB` : "немає оцінки", "наступні 1–2 блоки"], ["Без поспіху", c.fees.slow != null ? `${dec(c.fees.slow)} сат/vB` : "немає оцінки", "протягом доби"], ["Складність", new Intl.NumberFormat("uk-UA", { notation: "compact", maximumFractionDigits: 2 }).format(c.difficulty), ""]].map(([k, v, s]) => <div key={k}><dt className="text-sm text-soft">{k}</dt><dd className="mt-0.5 text-xl font-semibold tabular-nums">{v}</dd><dd className="text-sm text-soft">{s}</dd></div>)}
              </dl>
            </div>
          );
        }}</Load>
      </Panel>
      <div className="grid gap-4 lg:grid-cols-[1.6fr_1fr]">
        <Panel title="Останні блоки">
          <Load q={chain}>{(c) => (
            <Scroll><table className="tbl"><thead><tr><th>Висота</th><th>Час</th><th className="num">Транзакцій</th><th className="num">Заповнення</th></tr></thead>
              <tbody>{c.blocks.map((b) => <tr key={b.hash}><td><Link className="link tabular-nums" href={`/block/${b.height}`}>{nf.format(b.height)}</Link></td><td className="whitespace-nowrap">{dateTime(b.time)}</td><td className="num">{nf.format(b.tx_count)}</td><td className="num">{dec((b.weight / 4_000_000) * 100, 1)}%</td></tr>)}</tbody></table></Scroll>
          )}</Load>
        </Panel>
        <div className="space-y-4">
          <Panel title="Робота">
            <Load q={counts}>{(c) => <KV rows={[["Відкриті справи", <Link key="a" className="link" href="/cases">{c.cases_open}</Link>], ["Доказів прийнято", c.evidence], ["Знайдено гаманців", <Link key="b" className="link" href="/wallets">{c.wallets}</Link>], ["Активів", <Link key="c" className="link" href="/assets">{c.assets}, володіння доведено: {c.assets_verified}</Link>], ["Транзакції в роботі", <Link key="d" className="link" href="/transactions">{c.tx_pending}</Link>], ["Фонові завдання", c.jobs_active]]} />}</Load>
          </Panel>
          <Panel title="З'єднання" aside={<Link className="link" href="/settings">Докладно</Link>}>
            <Load q={status}>{(s) => <KV rows={[service("Bitcoin Core", s.core), service("Esplora", s.esplora), service("PostgreSQL", s.postgres), service("Redis", s.redis), service("Фоновий процес", s.worker), ["Помічник ШІ", s.ai.ok ? <State tone="info">налаштовано: {s.ai.model}</State> : <State tone="mute">{s.ai.error}</State>]]} />}</Load>
          </Panel>
        </div>
      </div>
      <Panel title="Ваші останні пошуки" aside={<Link className="link" href="/research">Уся історія</Link>}>
        <Load q={lookups}>{(l) => l.items.length ? <ul className="grid gap-x-8 gap-y-2 sm:grid-cols-2">{l.items.map((i) => <li key={i.id} className="flex justify-between gap-4"><Link className="link hash truncate" href={`/${i.kind}/${i.query}`}>{i.kind === "block" ? `Блок ${i.query}` : short(i.query, 12)}</Link><span className="shrink-0 text-sm text-soft">{ago(i.created_at)}</span></li>)}</ul> : <Empty>Знайдіть адресу, транзакцію або блок у полі вгорі, і вони з&apos;являться тут.</Empty>}</Load>
      </Panel>
    </Page>
  );
}
