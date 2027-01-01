"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { api, useApi } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { can, useMe } from "@/components/shell";
import { Empty, Field, Form, Load, Page, Panel, Scroll } from "@/components/ui";

interface Row { id: string; title: string; kind: "address" | "tx" | "case"; sha256: string; created_at: string }

export default function Reports() {
  const router = useRouter(), { me } = useMe(), q = useApi<Row[]>("/reports");
  return (
    <Page title="Звіти" intro="Знімок дослідження на момент створення. Звіт не змінюється, а його геш SHA-256 записано в журнал аудиту.">
      {can(me, "analyst") && <Panel title="Новий звіт"><Form label="Створити звіт" submit={async (f) => { const s = String(f.get("s")).trim(); const r = await api.post<Row>("/reports", { kind: /^[0-9a-fA-F]{64}$/.test(s) ? "tx" : "address", subject: s }); router.push(`/reports/${r.id}`); }}><Field label="Адреса або txid" hint="Звіт за справою створюється на сторінці справи"><input name="s" className="field hash" required spellCheck={false} /></Field></Form></Panel>}
      <Panel title="Створені звіти"><Load q={q}>{(l) => l.length ? <Scroll><table className="tbl"><thead><tr><th>Звіт</th><th>Створено</th><th>SHA-256</th></tr></thead><tbody>{l.map((r) => <tr key={r.id}><td><Link className="link break-all" href={`/reports/${r.id}`}>{r.title}</Link></td><td className="whitespace-nowrap">{dateTime(r.created_at)}</td><td className="hash" title={r.sha256}>{r.sha256.slice(0, 16)}…</td></tr>)}</tbody></table></Scroll> : <Empty>Звітів ще немає.</Empty>}</Load></Panel>
    </Page>
  );
}
