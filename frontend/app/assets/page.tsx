"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { api, useApi, type Asset, type Case } from "@/lib/api";
import { ago, btc, short } from "@/lib/format";
import { can, useMe } from "@/components/shell";
import { Empty, Field, Form, Load, Loading, Modal, Page, Panel, Scroll, State } from "@/components/ui";

export default function Assets() { return <Suspense fallback={<Loading />}><List /></Suspense>; }

function List() {
  const router = useRouter(), preset = useSearchParams().get("add") ?? "", { me } = useMe(), [open, setOpen] = useState(!!preset), [arch, setArch] = useState(false), [find, setFind] = useState("");
  const q = useApi<Asset[]>(`/assets?archived=${arch}`, { refreshInterval: 30_000 }), clients = useApi<{ id: string; name: string }[]>(open ? "/clients" : null), cases = useApi<{ items: Case[] }>(open ? "/cases?limit=200" : null);
  const add = can(me, "analyst") && <button className="btn-main" onClick={() => setOpen(true)}>Додати адресу</button>;
  return (
    <Page title="Реєстр активів" intro="Адреси, за якими ви стежите. Переказ можна підготувати лише після того, як власник підписом доведе володіння адресою." actions={add}>
      <Load q={q}>{(all) => {
        const l = all.filter((a) => !find || [a.label, a.address, a.client_name].some((x) => x?.toLowerCase().includes(find.toLowerCase()))), known = all.filter((a) => a.balance), ver = known.filter((a) => a.ownership === "verified"), sum = (x: Asset[]) => x.reduce((s, a) => s + a.balance!.confirmed, 0);
        return <Panel>
          {known.length > 0 && <dl className="mb-6 flex flex-wrap gap-x-12 gap-y-4"><div><dt className="text-soft">Разом за адресами</dt><dd className="font-display text-2xl font-medium tabular-nums">{btc(sum(known))}</dd></div><div><dt className="text-soft">З доведеним володінням</dt><dd className="font-display text-2xl font-medium tabular-nums">{btc(sum(ver))}</dd></div></dl>}
          <div className="mb-4 flex flex-wrap items-center gap-4"><input aria-label="Фільтр активів" placeholder="Назва, адреса або клієнт" className="field !w-64" value={find} onChange={(e) => setFind(e.target.value)} /><label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={arch} onChange={(e) => setArch(e.target.checked)} />Показати архів</label></div>
          {l.length ? <Scroll><table className="tbl"><thead><tr><th>Назва</th><th>Адреса</th><th>Клієнт</th><th className="num">Баланс</th><th>Оновлено</th><th>Володіння</th></tr></thead><tbody>{l.map((a) => <tr key={a.id}><td><Link className="link" href={`/assets/${a.id}`}>{a.label}</Link></td><td className="hash whitespace-nowrap" title={a.address}>{short(a.address)}</td><td>{a.client_name ?? "—"}</td><td className="num font-medium">{a.balance ? btc(a.balance.confirmed) : "ще не отримано"}</td><td className="whitespace-nowrap text-soft">{a.balance ? ago(a.balance.at) : "—"}</td><td>{a.ownership === "verified" ? <State tone="good">доведено</State> : <State tone="warn">не доведено</State>}</td></tr>)}</tbody></table></Scroll> : <Empty action={!find && !arch && add}>{find ? "За цим фільтром нічого немає." : arch ? "Архів порожній." : "Реєстр порожній. Додайте адресу вручну або з проаналізованого гаманця."}</Empty>}
        </Panel>;
      }}</Load>
      <Modal title="Додати адресу" open={open} close={() => { setOpen(false); if (preset) router.replace("/assets"); }}>
        <Form label="Додати в реєстр" submit={async (f) => { const r = await api.post<{ created: Asset[] }>("/assets", { items: [{ address: f.get("address"), label: f.get("label") }], client_id: f.get("client_id") || null, case_id: f.get("case_id") || null, notes: f.get("notes") || null }); router.push(`/assets/${r.created[0].id}`); }}>
          <Field label="Адреса"><input name="address" className="field hash" defaultValue={preset} required spellCheck={false} /></Field>
          <Field label="Назва"><input name="label" className="field" required maxLength={200} autoFocus /></Field>
          <Field label="Клієнт" hint="Лишіть порожнім, якщо адреса ваша"><select name="client_id" className="field"><option value="">Без клієнта</option>{clients.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></Field>
          <Field label="Справа"><select name="case_id" className="field"><option value="">Без справи</option>{cases.data?.items.map((c) => <option key={c.id} value={c.id}>{c.number}: {c.title}</option>)}</select></Field>
          <Field label="Примітки"><textarea name="notes" className="field min-h-20" /></Field>
        </Form>
      </Modal>
    </Page>
  );
}
