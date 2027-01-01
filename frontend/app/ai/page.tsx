"use client";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { api, useApi, type Assumption } from "@/lib/api";
import { dateTime, short } from "@/lib/format";
import { can, useMe, useStatus } from "@/components/shell";
import { Action, Confidence, Empty, Form, Load, Loading, Notice, Page, Panel, Ref, State } from "@/components/ui";

interface Conv { id: string; title: string; subject_kind: "address" | "tx" | "block" | null; subject_ref: string | null }
interface Msg { id: number; role: "user" | "assistant"; content: string; model: string | null; created_at: string; data: { facts: { text: string; verified: boolean; refs: { ref: string; verified: boolean }[] }[]; assumptions: Assumption[]; unknowns: string[]; sources: { kind: string; ref: string }[]; usage: { input: number | null; output: number | null } } | null }

export default function Ai() { return <Suspense fallback={<Loading />}><Assistant /></Suspense>; }

function Assistant() {
  const router = useRouter(), id = useSearchParams().get("c"), { me } = useMe(), status = useStatus(), list = useApi<Conv[]>("/ai/conversations"), write = can(me, "analyst");
  const start = async () => { const c = await api.post<Conv>("/ai/conversations", {}); void list.mutate(); router.push(`/ai?c=${c.id}`); };
  return (
    <Page title="Помічник ШІ" intro="Пояснює адреси й транзакції за даними блокчейну. Модель отримує лише публічні дані ланцюга: докази, гаманці та клієнти їй недоступні." actions={write && <Action className="btn-main" run={start}>Нова розмова</Action>}>
      {status.data && !status.data.ai.ok && <Notice tone="warn" title={status.data.ai.error} action={me.role === "admin" && <a className="btn-quiet" href="/settings">Відкрити налаштування</a>}>Помічник запрацює, щойно адміністратор додасть ключ Claude API, OpenAI або адресу локальної моделі.</Notice>}
      <div className="grid gap-4 lg:grid-cols-[1fr_16rem]">
        <div className="min-w-0">{id ? <Chat key={id} id={id} write={write} /> : <Panel><Empty>Виберіть розмову або почніть нову. Запитайте, наприклад, чи схожа транзакція на CoinJoin або що відомо про давню адресу: вставте txid чи адресу просто в питання.</Empty></Panel>}</div>
        <Panel title="Розмови"><Load q={list}>{(l) => l.length ? <ul className="space-y-1">{l.map((c) => <li key={c.id}><button onClick={() => router.push(`/ai?c=${c.id}`)} aria-current={c.id === id} className={`w-full truncate rounded-md px-2 py-1.5 text-left text-sm ${c.id === id ? "bg-brand text-white" : "hover:bg-raised"}`}>{c.title}</button></li>)}</ul> : <p className="text-sm text-soft">Розмов ще немає.</p>}</Load></Panel>
      </div>
    </Page>
  );
}

function Chat({ id, write }: { id: string; write: boolean }) {
  const router = useRouter(), q = useApi<Conv & { messages: Msg[] }>(`/ai/conversations/${id}`);
  return <Load q={q}>{(c) => (
    <Panel title={c.subject_ref ? <>Про <Ref kind={c.subject_kind!} id={c.subject_ref} /></> : c.title} aside={<Action className="link text-sm" run={async () => { await api.del(`/ai/conversations/${id}`); router.replace("/ai"); location.reload(); }}>Видалити розмову</Action>}>
      <div className="space-y-8">
        {c.messages.map((m) => m.role === "user" ? <p key={m.id} className="ml-auto w-fit max-w-prose rounded-lg bg-brand px-4 py-2.5 break-words whitespace-pre-wrap text-white">{m.content}</p> : <Answer key={m.id} m={m} />)}
        {write && <Form label="Запитати" submit={async (f, form) => { await api.post(`/ai/conversations/${id}/messages`, { content: f.get("q") }); form.reset(); await q.mutate(); }}>
          <textarea name="q" aria-label="Питання" className="field min-h-24" required maxLength={6000} placeholder="Ваше питання. Не вставляйте приватні ключі та seed-фрази: платформа їх заблокує." />
        </Form>}
      </div>
    </Panel>
  )}</Load>;
}

function Answer({ m }: { m: Msg }) {
  const d = m.data;
  return (
    <article className="space-y-5">
      <p className="max-w-prose whitespace-pre-wrap">{m.content}</p>
      {d && <>
        {d.facts.length > 0 && <div><h3>Факти з даних</h3><ul className="mt-2 space-y-2">{d.facts.map((f, i) => <li key={i}>{f.text}{f.refs.map((r) => <span key={r.ref} className="ml-2 inline-block" title={r.ref}><State tone={r.verified ? "good" : "bad"}><span className="hash">{short(r.ref)}</span>{!r.verified && " немає в даних"}</State></span>)}{!f.refs.length && <span className="ml-2"><State tone="warn">без посилання</State></span>}</li>)}</ul></div>}
        {d.assumptions.length > 0 && <div><h3>Припущення</h3><ul className="mt-2 space-y-3">{d.assumptions.map((a, i) => <li key={i}>{a.text}<p className="text-sm text-soft">{a.basis}</p><Confidence level={a.confidence} /></li>)}</ul></div>}
        {d.unknowns.length > 0 && <div><h3>Чого дані не показують</h3><ul className="mt-2 list-disc space-y-1 pl-5">{d.unknowns.map((u, i) => <li key={i}>{u}</li>)}</ul></div>}
        <p className="text-sm text-soft">{m.model}, {dateTime(m.created_at)}. {d.sources.length ? `Об'єктів, переданих моделі: ${d.sources.length}.` : "Дані блокчейну до цього питання не додавалися."}</p>
      </>}
    </article>
  );
}
