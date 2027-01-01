"use client";
import Link from "next/link";
import { use, useState } from "react";
import { api, useApi } from "@/lib/api";
import { date, dateTime } from "@/lib/format";
import { ClientFields } from "@/components/client-form";
import { can, useMe } from "@/components/shell";
import { Empty, Field, Form, KV, Load, Modal, Page, Panel, State } from "@/components/ui";

interface Auth { id: string; case_id: string | null; basis: string; scope: string; document_id: string | null; document_name: string | null; document_sha256: string | null; valid_until: string | null; expired: boolean; status: "pending" | "verified" | "rejected" | "revoked"; review_note: string | null; reviewed_at: string | null; created_at: string }
interface Full { id: string; name: string; email: string | null; reference: string | null; notes: string | null; authorizations: Auth[]; cases: { id: string; number: string; title: string }[]; assets: { id: string; label: string; ownership: string }[] }
const BASIS: Record<string, string> = { owner: "Власник", heir: "Спадкоємець", court_order: "Рішення суду", power_of_attorney: "Довіреність", corporate: "Уповноважена особа компанії" };
const STATUS = { pending: ["warn", "очікує перевірки"], verified: ["good", "підтверджено"], rejected: ["bad", "відхилено"], revoked: ["mute", "відкликано"] } as const;

export default function ClientPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params), { me } = useMe(), q = useApi<Full>(`/clients/${id}`), [modal, setModal] = useState<"auth" | "edit" | null>(null), [review, setReview] = useState<{ a: Auth; decision: "verified" | "rejected" | "revoked" } | null>(null);
  const write = can(me, "analyst");
  return <Load q={q}>{(c) => (
    <Page title={c.name} back={{ href: "/clients", label: "Усі клієнти" }} actions={write && <><button className="btn-main" onClick={() => setModal("auth")}>Додати повноваження</button><button className="btn-quiet" onClick={() => setModal("edit")}>Змінити дані</button></>}>
      <Panel><KV rows={[["Пошта", c.email], ["Договір", c.reference], ["Примітки", c.notes && <span key="n" className="whitespace-pre-wrap">{c.notes}</span>]]} /></Panel>
      <Panel title="Повноваження">
        {c.authorizations.length ? <ul className="divide-y divide-line/60">{c.authorizations.map((a) => (
          <li key={a.id} className="space-y-2 py-4 first:pt-0">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1"><b>{BASIS[a.basis]}</b>{a.status === "verified" && a.expired ? <State tone="bad">строк минув</State> : <State tone={STATUS[a.status][0]}>{STATUS[a.status][1]}</State>}<span className="text-sm text-soft">{a.valid_until ? `діє до ${date(a.valid_until)}` : "безстроково"}, {a.case_id ? `лише справа ${c.cases.find((x) => x.id === a.case_id)?.number ?? ""}` : "усі справи клієнта"}</span></div>
            <p className="max-w-prose whitespace-pre-wrap">{a.scope}</p>
            {a.document_id && <p className="text-sm"><Link className="link" href={`/evidence/${a.document_id}`}>{a.document_name}</Link> <span className="hash text-soft" title={a.document_sha256 ?? ""}>{a.document_sha256?.slice(0, 16)}…</span></p>}
            {a.review_note && <p className="text-sm text-soft">Рішення від {dateTime(a.reviewed_at)}: {a.review_note}</p>}
            {me.role === "admin" && a.status === "pending" && <div className="flex gap-2"><button className="btn-main" onClick={() => setReview({ a, decision: "verified" })}>Підтвердити</button><button className="btn-danger" onClick={() => setReview({ a, decision: "rejected" })}>Відхилити</button></div>}
            {me.role === "admin" && a.status === "verified" && <button className="btn-danger" onClick={() => setReview({ a, decision: "revoked" })}>Відкликати</button>}
          </li>))}</ul> : <Empty>Додайте документ, який підтверджує право клієнта на активи. Його перевіряє адміністратор.</Empty>}
      </Panel>
      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Справи">{c.cases.length ? <ul className="space-y-2">{c.cases.map((x) => <li key={x.id}><Link className="link" href={`/cases/${x.id}`}>{x.number}</Link> {x.title}</li>)}</ul> : <p className="text-soft">Справ немає.</p>}</Panel>
        <Panel title="Активи">{c.assets.length ? <ul className="space-y-2">{c.assets.map((x) => <li key={x.id} className="flex flex-wrap justify-between gap-3"><Link className="link" href={`/assets/${x.id}`}>{x.label}</Link>{x.ownership === "verified" ? <State tone="good">володіння доведено</State> : <State tone="warn">не доведено</State>}</li>)}</ul> : <p className="text-soft">Активів немає.</p>}</Panel>
      </div>
      <Modal title="Нове повноваження" open={modal === "auth"} close={() => setModal(null)}>
        <Form label="Передати на перевірку" submit={async (f) => { for (const k of ["case_id", "valid_until"]) if (!f.get(k)) f.delete(k); if (f.get("valid_until")) f.set("valid_until", `${f.get("valid_until")}T23:59:59Z`); await api.post(`/clients/${id}/authorizations`, f); }} onDone={() => { setModal(null); void q.mutate(); }}>
          <Field label="Підстава"><select name="basis" className="field">{Object.entries(BASIS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
          <Field label="Що дозволено" hint="Наприклад: аналіз файлу wallet.dat і переказ коштів на адресу клієнта"><textarea name="scope" className="field min-h-20" required /></Field>
          <Field label="Документ" hint="Підписана заява, договір, свідоцтво або рішення"><input name="document" type="file" className="field" required /></Field>
          <div className="grid gap-4 sm:grid-cols-2"><Field label="Справа"><select name="case_id" className="field"><option value="">Усі справи</option>{c.cases.map((x) => <option key={x.id} value={x.id}>{x.number}</option>)}</select></Field><Field label="Діє до"><input name="valid_until" type="date" className="field" /></Field></div>
        </Form>
      </Modal>
      <Modal title="Дані клієнта" open={modal === "edit"} close={() => setModal(null)}><Form label="Зберегти" submit={(f) => api.put(`/clients/${id}`, ClientFields.read(f))} onDone={() => { setModal(null); void q.mutate(); }}><ClientFields v={c} /></Form></Modal>
      <Modal title={review?.decision === "verified" ? "Підтвердити повноваження" : review?.decision === "rejected" ? "Відхилити повноваження" : "Відкликати повноваження"} open={!!review} close={() => setReview(null)}>
        {review && <Form danger={review.decision !== "verified"} label={{ verified: "Підтвердити", rejected: "Відхилити", revoked: "Відкликати" }[review.decision]} submit={(f) => api.post(`/authorizations/${review.a.id}/review`, { decision: review.decision, note: f.get("note") })} onDone={() => { setReview(null); void q.mutate(); }}>
          <Field label="Обґрунтування" hint="Що саме перевірено і як. Запис лишиться в журналі аудиту."><textarea name="note" className="field min-h-24" required minLength={3} /></Field></Form>}
      </Modal>
    </Page>
  )}</Load>;
}
