"use client";
import Link from "next/link";
import { use, useState } from "react";
import { api, useApi, type Asset } from "@/lib/api";
import { btc, dateTime, nf, SOURCE } from "@/lib/format";
import { BalanceChart } from "@/components/charts";
import { can, useMe } from "@/components/shell";
import { TX_STATUS } from "@/components/tx-status";
import { Action, Copy, Empty, Field, Form, KV, Load, Modal, Notice, Page, Panel, Ref, Scroll, State } from "@/components/ui";

interface Proof { id: string; message: string; status: "issued" | "verified" | "failed" | "expired"; method: string | null; detail: string | null; expires_at: string; created_at: string; verified_at: string | null }
type Full = Asset & { case_number: string | null; authorized: boolean | null; snapshots: { at: string; confirmed: number }[]; proofs: Proof[]; transactions: { id: string; status: keyof typeof TX_STATUS; amount: number; created_at: string }[] };

export default function AssetPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params), { me } = useMe(), q = useApi<Full>(`/assets/${id}`), [edit, setEdit] = useState(false), clients = useApi<{ id: string; name: string }[]>(edit ? "/clients" : null);
  const write = can(me, "analyst"), patch = (b: object) => api.patch(`/assets/${id}`, b).then(() => q.mutate());
  return <Load q={q}>{(a) => {
    const ready = a.ownership === "verified" && a.authorized !== false && !a.archived;
    return (
      <Page title={a.label} back={{ href: "/assets", label: "Усі активи" }} intro={<Ref kind="address" id={a.address} full />} actions={write && <>
        {ready ? <Link className="btn-main" href={`/transactions/new?asset=${a.id}`}>Підготувати переказ</Link> : null}
        <Action run={async () => { await api.post(`/assets/${id}/refresh`); void q.mutate(); }}>Оновити баланс</Action><button className="btn-quiet" onClick={() => setEdit(true)}>Змінити</button>
      </>}>
        {a.archived && <Notice tone="mute" title="Актив в архіві" action={write && <Action run={() => patch({ archived: false })}>Повернути з архіву</Action>} />}
        <Panel>
          <p className="text-soft">Підтверджений баланс</p><p className="font-display text-3xl font-medium tabular-nums">{a.balance ? btc(a.balance.confirmed) : "ще не отримано"}</p>
          {a.balance && a.balance.unconfirmed !== 0 && <p className="text-sm text-gold">{btc(a.balance.unconfirmed, true)} ще не підтверджено</p>}
          <div className="mt-5"><KV rows={[["Тип адреси", a.type_name], ["Клієнт", a.client_id ? <Link key="c" className="link" href={`/clients/${a.client_id}`}>{a.client_name}</Link> : "власний актив"], ["Повноваження клієнта", a.authorized == null ? "не потрібне" : a.authorized ? <State key="p" tone="good">підтверджено</State> : <State key="p" tone="warn">немає чинного</State>], ["Справа", a.case_id ? <Link key="s" className="link" href={`/cases/${a.case_id}`}>{a.case_number}</Link> : "—"], ["Дані балансу", a.balance ? `${dateTime(a.balance.at)}, блок ${nf.format(a.balance.height)}, ${SOURCE[a.balance.source]}` : "—"], ["Стеження", a.monitor ? "увімкнено: зміни балансу потрапляють у журнал" : "вимкнено"], ["Примітки", a.notes && <span key="n" className="whitespace-pre-wrap">{a.notes}</span>]]} /></div>
        </Panel>
        {a.snapshots.length > 1 && <Panel title="Баланс за час стеження"><BalanceChart points={a.snapshots.map((s) => ({ time: Date.parse(s.at) / 1000, balance: s.confirmed }))} /></Panel>}
        <Ownership a={a} write={write} done={() => void q.mutate()} />
        <Panel title="Перекази">{a.transactions.length ? <Scroll><table className="tbl"><thead><tr><th>Створено</th><th className="num">Сума</th><th>Стан</th></tr></thead><tbody>{a.transactions.map((t) => <tr key={t.id}><td><Link className="link" href={`/transactions/${t.id}`}>{dateTime(t.created_at)}</Link></td><td className="num">{btc(t.amount)}</td><td><State tone={TX_STATUS[t.status][0]}>{TX_STATUS[t.status][1]}</State></td></tr>)}</tbody></table></Scroll> : <p className="text-soft">Переказів із цієї адреси ще не готували.</p>}</Panel>
        <Modal title="Змінити актив" open={edit} close={() => setEdit(false)}>{clients.data && <div className="space-y-5"><Form label="Зберегти" submit={(f) => patch({ label: f.get("label"), notes: f.get("notes") || null, client_id: f.get("client_id") || null, monitor: f.get("monitor") === "on" })} onDone={() => setEdit(false)}>
          <Field label="Назва"><input name="label" className="field" defaultValue={a.label} required /></Field>
          <Field label="Клієнт"><select name="client_id" className="field" defaultValue={a.client_id ?? ""}><option value="">Власний актив</option>{clients.data.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></Field>
          <Field label="Примітки"><textarea name="notes" className="field min-h-20" defaultValue={a.notes ?? ""} /></Field>
          <label className="flex items-center gap-2"><input name="monitor" type="checkbox" defaultChecked={a.monitor} />Стежити за балансом</label>
        </Form>{!a.archived && <div className="border-t border-line pt-4"><Action className="btn-danger" run={async () => { await patch({ archived: true }); setEdit(false); }}>Перемістити в архів</Action></div>}</div>}</Modal>
      </Page>
    );
  }}</Load>;
}

function Ownership({ a, write, done }: { a: Full; write: boolean; done: () => void }) {
  const open = a.proofs.find((p) => p.status === "issued" || (p.status === "failed" && Date.parse(p.expires_at) > Date.now())), ok = a.proofs.find((p) => p.status === "verified"), [msg, setMsg] = useState<{ ok: boolean; detail: string }>();
  return (
    <Panel title="Доказ володіння" aside={a.ownership === "verified" ? <State tone="good">доведено {dateTime(a.ownership_at)}</State> : <State tone="warn">не доведено</State>}>
      {a.ownership === "verified" && ok ? <KV rows={[["Спосіб", ok.method], ["Підписаний текст", <span key="m" className="hash break-all">{ok.message}</span>]]} />
        : !write ? <p className="text-soft">Запит на підпис створює аналітик.</p>
        : open ? <div className="space-y-5">
          <ol className="list-decimal space-y-3 pl-5">
            <li>Передайте власнику цей текст. Він має підписати його без змін до {dateTime(open.expires_at)}.
              <div className="mt-2 flex flex-wrap items-start gap-3 rounded-md bg-ground p-3"><code className="hash min-w-0 flex-1 basis-60 break-all">{open.message}</code><Copy text={open.message} /></div></li>
            <li>Власник підписує повідомлення у своєму гаманці: Sparrow (Tools, Sign/Verify Message), Electrum (Tools, Sign/verify message) або Bitcoin Core.{a.type === "p2pkh" && <div className="mt-2 flex flex-wrap items-start gap-3 rounded-md bg-ground p-3"><code className="hash min-w-0 flex-1 basis-60 break-all">bitcoin-cli signmessage &quot;{a.address}&quot; &quot;{open.message}&quot;</code><Copy text={`bitcoin-cli signmessage "${a.address}" "${open.message}"`} /></div>}</li>
            <li>Вставте отриманий підпис. Приймаються BIP 137 і BIP 322.</li>
          </ol>
          {msg && !msg.ok && <Notice tone="bad" title={msg.detail} />}
          <Form label="Перевірити підпис" submit={async (f) => { const r = await api.post<{ ok: boolean; detail: string }>(`/proofs/${open.id}/verify`, { signature: f.get("s") }); setMsg(r); done(); }}><Field label="Підпис" hint="Лише підпис. Приватний ключ або seed-фразу платформа відхилить."><textarea name="s" className="field hash min-h-20" required spellCheck={false} /></Field></Form>
        </div>
        : <Empty action={<Action className="btn-main" run={async () => { await api.post(`/assets/${a.id}/proofs`); done(); }}>Створити запит на підпис</Action>}>Власник підписує унікальний текст своїм гаманцем. Це доводить контроль над адресою, не розкриває ключ і не рухає кошти.</Empty>}
    </Panel>
  );
}
