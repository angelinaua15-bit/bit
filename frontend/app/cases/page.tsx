"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, useApi, type Case } from "@/lib/api";
import { date } from "@/lib/format";
import { can, useMe } from "@/components/shell";
import { Empty, Field, Form, Load, Modal, Page, Panel, Scroll, State } from "@/components/ui";

export default function Cases() {
  const router = useRouter(), { me } = useMe(), [open, setOpen] = useState(false), q = useApi<{ items: Case[] }>("/cases"), clients = useApi<{ id: string; name: string }[]>(open ? "/clients" : null);
  const add = can(me, "analyst") && <button className="btn-main" onClick={() => setOpen(true)}>Відкрити справу</button>;
  return (
    <Page title="Справи й докази" intro="Справа об'єднує файли, клієнта, кроки відновлення та повний ланцюг зберігання." actions={add}>
      <Panel><Load q={q}>{(d) => d.items.length ? <Scroll><table className="tbl"><thead><tr><th>Номер</th><th>Назва</th><th>Клієнт</th><th className="num">Доказів</th><th>Стан</th><th>Відкрито</th></tr></thead><tbody>{d.items.map((c) => <tr key={c.id}><td className="whitespace-nowrap"><Link className="link" href={`/cases/${c.id}`}>{c.number}</Link></td><td>{c.title}</td><td>{c.client_name ?? "—"}</td><td className="num">{c.evidence_count}</td><td>{c.status === "closed" ? <State tone="mute">закрита</State> : c.read_only ? <State tone="info">лише читання</State> : <State tone="good">відкрита</State>}</td><td>{date(c.created_at)}</td></tr>)}</tbody></table></Scroll> : <Empty action={add}>Справ ще немає. Відкрийте першу, щоб прийняти файл гаманця або інший доказ.</Empty>}</Load></Panel>
      <Modal title="Нова справа" open={open} close={() => setOpen(false)}>
        <Form label="Відкрити справу" submit={async (f) => { const c = await api.post<Case>("/cases", { title: f.get("title"), description: f.get("description") || null, client_id: f.get("client_id") || null }); router.push(`/cases/${c.id}`); }}>
          <Field label="Назва"><input name="title" className="field" required maxLength={200} autoFocus /></Field>
          <Field label="Клієнт" hint={clients.data?.length === 0 ? "Клієнтів ще немає. Додати їх можна й пізніше." : undefined}><select name="client_id" className="field"><option value="">Без клієнта</option>{clients.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></Field>
          <Field label="Опис"><textarea name="description" className="field min-h-24" /></Field>
        </Form>
      </Modal>
    </Page>
  );
}
