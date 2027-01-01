"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { use, useState } from "react";
import { api, useApi, type Case, type Evidence } from "@/lib/api";
import { bytes, dateTime } from "@/lib/format";
import { can, useMe, useStatus } from "@/components/shell";
import { Action, Empty, Failure, Field, Form, KV, Load, Modal, Notice, Page, Panel, Scroll, State } from "@/components/ui";

interface Rec { id: string; step: string; summary: string; outcome: "planned" | "success" | "failed" | "info"; created_at: string }
type Full = Case & { evidence: Evidence[]; records: Rec[]; authorized: boolean };
const STEP: Record<string, string> = { intake: "Приймання", analysis: "Аналіз", restore: "Відновлення гаманця", password: "Робота власника з паролем", export: "Передача копії", other: "Інше" };
const OUT = { planned: ["info", "заплановано"], success: ["good", "успішно"], failed: ["bad", "невдало"], info: ["mute", "примітка"] } as const;

const EvidenceState = ({ e }: { e: Evidence }) => e.status === "pending" ? <State tone="warn">аналізується</State> : e.status === "failed" ? <State tone="bad">помилка</State> : e.verified_ok === false ? <State tone="bad">цілісність порушено</State> : e.expected_sha256 && e.expected_sha256 !== e.sha256 ? <State tone="bad">геш не той, що очікували</State> : <State tone="good">проаналізовано</State>;

export default function CasePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params), router = useRouter(), { me } = useMe(), [modal, setModal] = useState<"upload" | "inbox" | "edit" | null>(null);
  const q = useApi<Full>(`/cases/${id}`, { refreshInterval: (d) => (d?.evidence.some((e) => e.status === "pending") ? 1500 : 0) }), maxMb = useStatus().data?.max_upload_mb;
  const clients = useApi<{ id: string; name: string }[]>(modal === "edit" ? "/clients" : null);
  const patch = (b: object) => api.patch(`/cases/${id}`, b).then(() => q.mutate()), close = () => { setModal(null); void q.mutate(); };
  return <Load q={q}>{(c) => {
    const write = can(me, "analyst") && c.status === "open" && !c.read_only;
    return (
      <Page title={c.title} back={{ href: "/cases", label: "Усі справи" }} intro={<>{c.number}. {c.description}</>} actions={<>
        {can(me, "analyst") && <Action className="btn-main" run={async () => { const r = await api.post<{ id: string }>("/reports", { kind: "case", subject: c.id }); router.push(`/reports/${r.id}`); }}>Створити звіт</Action>}
        {write && <button className="btn-quiet" onClick={() => setModal("edit")}>Змінити</button>}
        {can(me, "analyst") && !c.read_only && <Action run={() => patch({ status: c.status === "open" ? "closed" : "open" })}>{c.status === "open" ? "Закрити справу" : "Відкрити знову"}</Action>}
      </>}>
        {c.read_only && <Notice tone="info" title="Режим лише для читання" action={me.role === "admin" && <Action run={() => patch({ read_only: false })}>Вимкнути режим</Action>}>Докази можна переглядати й перевіряти, але нічого не можна додати чи змінити. Вимкнути режим може лише адміністратор.</Notice>}
        {c.status === "closed" && <Notice tone="mute" title="Справу закрито">Відкрийте її знову, щоб вносити зміни.</Notice>}
        <Panel><KV rows={[["Клієнт", c.client_id ? <Link key="c" className="link" href={`/clients/${c.client_id}`}>{c.client_name}</Link> : "не вказано"], ["Повноваження", !c.client_id ? "потрібен клієнт" : c.authorized ? <State key="a" tone="good">підтверджено</State> : <State key="a" tone="warn">не підтверджено: копії гаманців не видаються</State>], ["Відкрито", dateTime(c.created_at)]]} />
          {write && <div className="mt-4"><Action run={() => patch({ read_only: true })}>Увімкнути режим лише для читання</Action></div>}</Panel>
        <Panel title="Докази" aside={write && <span className="flex flex-wrap gap-2"><button className="btn-main" onClick={() => setModal("upload")}>Прийняти файл</button><button className="btn-quiet" onClick={() => setModal("inbox")}>З теки доказів</button></span>}>
          {c.evidence.length ? <Scroll><table className="tbl"><thead><tr><th>Файл</th><th>Що це</th><th className="num">Розмір</th><th>SHA-256</th><th>Стан</th><th>Прийнято</th></tr></thead><tbody>{c.evidence.map((e) => <tr key={e.id}><td><Link className="link break-all" href={`/evidence/${e.id}`}>{e.name}</Link></td><td>{e.title ?? "—"}</td><td className="num">{bytes(e.size)}</td><td className="hash" title={e.sha256}>{e.sha256.slice(0, 12)}…</td><td><EvidenceState e={e} /></td><td className="whitespace-nowrap">{dateTime(e.created_at)}</td></tr>)}</tbody></table></Scroll> : <Empty>Файлів ще немає. Кожен прийнятий файл отримує геш SHA-256, шифрується й більше не змінюється.</Empty>}
        </Panel>
        <Panel title="Журнал відновлення">
          {c.records.length ? <ol className="divide-y divide-line/60">{c.records.map((r) => <li key={r.id} className="py-3"><div className="flex flex-wrap items-center gap-x-4"><b>{STEP[r.step]}</b><State tone={OUT[r.outcome][0]}>{OUT[r.outcome][1]}</State><span className="ml-auto text-sm text-soft">{dateTime(r.created_at)}</span></div><p className="mt-1 max-w-prose whitespace-pre-wrap">{r.summary}</p></li>)}</ol> : <p className="text-soft">Записів ще немає.</p>}
          {write && <details className="mt-4 border-t border-line pt-4"><summary className="link w-fit">Додати запис</summary><div className="mt-4 max-w-xl"><Form label="Зберегти запис" submit={async (f, form) => { await api.post(`/cases/${id}/records`, { step: f.get("step"), outcome: f.get("outcome"), summary: f.get("summary"), evidence_id: f.get("evidence") || null }); form.reset(); void q.mutate(); }}>
            <div className="grid gap-4 sm:grid-cols-2"><Field label="Крок"><select name="step" className="field">{Object.entries(STEP).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field><Field label="Результат"><select name="outcome" className="field"><option value="info">примітка</option><option value="planned">заплановано</option><option value="success">успішно</option><option value="failed">невдало</option></select></Field></div>
            <Field label="Доказ"><select name="evidence" className="field"><option value="">Уся справа</option>{c.evidence.map((e) => <option key={e.id} value={e.id}>{e.name}</option>)}</select></Field>
            <Field label="Що зроблено" hint="Не записуйте сюди паролі, ключі та seed-фрази"><textarea name="summary" className="field min-h-24" required maxLength={4000} /></Field>
          </Form></div></details>}
        </Panel>
        <Modal title="Прийняти файл" open={modal === "upload"} close={() => setModal(null)}>
          <Form label="Прийняти файл" submit={(f) => api.post(`/cases/${id}/evidence`, f)} onDone={close}>
            <Field label="Файл" hint={maxMb && `До ${maxMb} МБ`}><input type="file" name="file" className="field" required /></Field>
            <Field label="Очікуваний SHA-256" hint="Необов'язково. Якщо геш уже відомий, платформа порівняє його з отриманим."><input name="expected_sha256" className="field hash" pattern="[0-9a-fA-F]{64}" /></Field>
          </Form>
        </Modal>
        <Modal title="Тека доказів" open={modal === "inbox"} close={() => setModal(null)}><Inbox caseId={id} done={close} /></Modal>
        <Modal title="Змінити справу" open={modal === "edit"} close={() => setModal(null)}>
          {clients.data && <Form label="Зберегти" submit={(f) => patch({ title: f.get("title"), description: f.get("description") || null, client_id: f.get("client_id") || null })} onDone={close}>
            <Field label="Назва"><input name="title" className="field" defaultValue={c.title} required /></Field>
            <Field label="Клієнт"><select name="client_id" className="field" defaultValue={c.client_id ?? ""}><option value="">Без клієнта</option>{clients.data.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select></Field>
            <Field label="Опис"><textarea name="description" className="field min-h-24" defaultValue={c.description ?? ""} /></Field>
          </Form>}
        </Modal>
      </Page>
    );
  }}</Load>;
}

interface Row { name: string; path: string; dir: boolean; size: number | null; modified: string }
function Inbox({ caseId, done }: { caseId: string; done: () => void }) {
  const [path, setPath] = useState(""), [pick, setPick] = useState<Set<string>>(new Set()), [seen, setSeen] = useState<Record<string, { sha256: string; type: string }>>({}), [fails, setFails] = useState<string[]>([]);
  const q = useApi<{ items: Row[] }>(`/inbox?path=${encodeURIComponent(path)}`);
  if (q.error) return <Failure error={q.error} />;
  return (
    <div className="space-y-4">
      <p className="text-sm text-soft">Платформа бачить цю теку лише для читання: оригінали на диску не змінюються, а час їхньої зміни записується в доказ.</p>
      {path && <button className="link text-sm" onClick={() => setPath(path.split("/").slice(0, -1).join("/"))}>На рівень вище</button>}
      <Load q={q}>{(d) => d.items.length ? <ul className="max-h-80 divide-y divide-line/60 overflow-y-auto">{d.items.map((r) => <li key={r.path} className="py-2 text-sm">{r.dir ? <button className="link" onClick={() => setPath(r.path)}>{r.name}/</button> : <div className="flex flex-wrap items-center gap-x-3"><label className="flex min-w-0 flex-1 items-center gap-2"><input type="checkbox" checked={pick.has(r.path)} onChange={() => { const n = new Set(pick); if (!n.delete(r.path)) n.add(r.path); setPick(n); }} /><span className="truncate">{r.name}</span></label><span className="text-soft">{bytes(r.size ?? 0)}</span><Action className="link" run={async () => { const x = await api.post<{ sha256: string; type: string }>("/inbox/inspect", { path: r.path }); setSeen({ ...seen, [r.path]: x }); }}>Оглянути</Action>{seen[r.path] && <p className="w-full text-soft">{seen[r.path].type}<br /><span className="hash break-all">{seen[r.path].sha256}</span></p>}</div>}</li>)}</ul> : <Empty>Тут порожньо. Покладіть файли в теку, вказану в EVIDENCE_INBOX.</Empty>}</Load>
      {fails.map((f) => <Notice key={f} tone="bad">{f}</Notice>)}
      <Action className="btn-main" disabled={!pick.size} run={async () => { const r = await api.post<{ path: string; ok: boolean; error?: string }[]>(`/cases/${caseId}/import`, { paths: [...pick] }); const bad = r.filter((x) => !x.ok).map((x) => `${x.path}: ${x.error}`); setFails(bad); setPick(new Set()); if (!bad.length) done(); }}>Прийняти вибрані ({pick.size})</Action>
    </div>
  );
}
