"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, useApi } from "@/lib/api";
import { can, useMe } from "@/components/shell";
import { ClientFields } from "@/components/client-form";
import { Empty, Form, Load, Modal, Page, Panel, Scroll, State } from "@/components/ui";

interface Row { id: string; name: string; email: string | null; reference: string | null; authorized: boolean; asset_count: number }

export default function Clients() {
  const router = useRouter(), { me } = useMe(), [open, setOpen] = useState(false), q = useApi<Row[]>("/clients");
  const add = can(me, "analyst") && <button className="btn-main" onClick={() => setOpen(true)}>Додати клієнта</button>;
  return (
    <Page title="Клієнти" intro="Для кого ведеться робота і на якій підставі. Без підтвердженого повноваження копії гаманців не видаються, а транзакції для активів клієнта не готуються." actions={add}>
      <Panel><Load q={q}>{(l) => l.length ? <Scroll><table className="tbl"><thead><tr><th>Ім&apos;я або назва</th><th>Пошта</th><th>Номер договору</th><th className="num">Активів</th><th>Повноваження</th></tr></thead><tbody>{l.map((c) => <tr key={c.id}><td><Link className="link" href={`/clients/${c.id}`}>{c.name}</Link></td><td>{c.email ?? "—"}</td><td>{c.reference ?? "—"}</td><td className="num">{c.asset_count}</td><td>{c.authorized ? <State tone="good">підтверджено</State> : <State tone="warn">немає чинного</State>}</td></tr>)}</tbody></table></Scroll> : <Empty action={add}>Клієнтів ще немає.</Empty>}</Load></Panel>
      <Modal title="Новий клієнт" open={open} close={() => setOpen(false)}><Form label="Додати клієнта" submit={async (f) => { const c = await api.post<Row>("/clients", ClientFields.read(f)); router.push(`/clients/${c.id}`); }}><ClientFields /></Form></Modal>
    </Page>
  );
}
