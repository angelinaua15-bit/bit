"use client";
import { useState } from "react";
import { api, useApi, type Check, type Me } from "@/lib/api";
import { dateTime, dec, nf, NETWORK } from "@/lib/format";
import { useMe, useStatus } from "@/components/shell";
import { Action, Copy, Field, Form, KV, Load, Modal, Notice, Page, Panel, Scroll, State } from "@/components/ui";

const Row = ({ name, c, more }: { name: string; c: Check; more?: string }) => <li className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1 border-b border-line/50 py-3 last:border-0"><div><p className="font-medium">{name}</p>{more && <p className="text-sm text-soft">{more}</p>}</div>{c.ok ? <State tone="good">працює{c.ms != null && `, ${c.ms} мс`}</State> : c.ok === null ? <State tone="mute">{c.error}</State> : <State tone="bad">{c.error}</State>}</li>;

export default function Settings() {
  const { me } = useMe(), s = useStatus();
  return (
    <Page title="Налаштування">
      <Panel title="З'єднання" aside={<Action className="link" run={() => s.mutate()}>Перевірити зараз</Action>}>
        <Load q={s} label="Опитуємо сервіси">{(d) => <>
          <ul>
            <Row name="Bitcoin Core" c={d.core} more={d.core.ok ? `${d.core.version}, блок ${nf.format(d.core.height ?? 0)}, вузлів поруч: ${d.core.peers}. ${d.core.synced ? "Синхронізовано" : `Синхронізація ${dec((d.core.progress ?? 0) * 100, 1)}%`}. txindex: ${d.core.txindex ? "так" : "ні"}, blockfilterindex: ${d.core.blockfilter ? "так" : "ні"}.` : undefined} />
            <Row name="Esplora API" c={d.esplora} more={d.esplora.ok ? `${d.esplora.host}, блок ${nf.format(d.esplora.height ?? 0)}. Цей сервіс бачить адреси, які ви досліджуєте.` : undefined} />
            <Row name="PostgreSQL" c={d.postgres} /><Row name="Redis" c={d.redis} /><Row name="Фоновий процес" c={d.worker} />
          </ul>
          <div className="mt-4"><KV rows={[["Мережа", NETWORK[d.network]], ["Джерело даних", { auto: "вузол, а за потреби Esplora", core: "лише власний вузол", esplora: "лише Esplora" }[d.mode]], ["Надсилання транзакцій", d.broadcast_enabled ? "дозволено" : "вимкнено"], ["Друга людина для затвердження", d.second_approver ? "обов'язкова" : "не вимагається"]]} /></div>
          <p className="mt-4 text-sm text-soft">Ці параметри змінюються у файлі .env на сервері й діють після перезапуску.</p>
        </>}</Load>
      </Panel>
      {me.role === "admin" && <AiSettings changed={() => void s.mutate()} />}
      <Security />
      {me.role === "admin" && <Users />}
    </Page>
  );
}

interface Ai { provider: "anthropic" | "openai" | null; model: string | null; base_url: string; has_key: boolean; origin: Record<string, string | null>; problem: string | null }
function AiSettings({ changed }: { changed: () => void }) {
  const q = useApi<Ai>("/settings/ai"), [test, setTest] = useState<string>(), [prov, setProv] = useState<string>();
  return <Panel title="Помічник ШІ"><Load q={q}>{(a) => {
    const p = prov ?? a.provider ?? "anthropic", custom = a.base_url && !["https://api.anthropic.com", "https://api.openai.com/v1"].includes(a.base_url) ? a.base_url : "";
    return <div className="max-w-xl space-y-5">
      {a.origin.ai_api_key === "broken" && <Notice tone="bad" title="Збережений ключ не розшифровується">Схоже, змінився MASTER_KEY. Введіть ключ API ще раз.</Notice>}
      <Form label="Зберегти" done="Збережено" submit={async (f) => { const key = String(f.get("key")); await api.put("/settings/ai", { provider: p, model: f.get("model") || null, base_url: f.get("base_url") || null, api_key: key || null }); setTest(undefined); await q.mutate(); changed(); }}>
        <Field label="Сервіс"><select className="field" value={p} onChange={(e) => setProv(e.target.value)}><option value="anthropic">Claude API (Anthropic)</option><option value="openai">OpenAI або сумісний сервіс, зокрема локальна Ollama</option></select></Field>
        <Field label="Модель" hint={p === "anthropic" ? "Порожнє поле означає claude-sonnet-5-6" : "Назва моделі обов'язкова. Вона має підтримувати JSON Schema."}><input name="model" className="field hash" key={p} defaultValue={p === a.provider ? a.model ?? "" : ""} required={p === "openai"} /></Field>
        <Field label="Ключ API" hint={a.has_key ? "Ключ збережено. Лишіть поле порожнім, щоб не змінювати." : "Зберігається зашифрованим і ніколи не показується."}><input name="key" type="password" className="field hash" autoComplete="off" placeholder={a.has_key ? "••••••••••••" : ""} /></Field>
        <Field label="Адреса сервісу" hint="Потрібна лише для власного або локального сервісу. Ollama на цьому Mac: http://host.docker.internal:11434/v1"><input name="base_url" type="url" className="field hash" key={p + custom} defaultValue={p === a.provider ? custom : ""} /></Field>
      </Form>
      {a.problem ? <State tone="warn">{a.problem}</State> : <div className="flex flex-wrap items-center gap-3"><Action run={async () => { const r = await api.post<{ answer: string; model: string }>("/settings/ai/test"); setTest(`${r.model}: ${r.answer}`); }}>Перевірити справжнім запитом</Action><Action className="btn-danger" run={async () => { await api.del("/settings/ai"); await q.mutate(); changed(); }}>Видалити збережене</Action></div>}
      {test && <Notice tone="good" title="Сервіс відповів">{test}</Notice>}
    </div>;
  }}</Load></Panel>;
}

function Security() {
  const { me, refresh } = useMe(), [setup, setSetup] = useState<{ secret: string; qr: string }>(), [off, setOff] = useState(false), [on, setOn] = useState(false);
  return (
    <Panel title="Ваш обліковий запис">
      <KV rows={[["Ім'я", me.name], ["Пошта", me.email], ["Останній вхід", dateTime(me.last_login_at)], ["Двофакторний вхід", me.totp_enabled ? <span key="t" className="flex flex-wrap items-center gap-4"><State tone="good">увімкнено</State><button className="link" onClick={() => setOff(true)}>Вимкнути</button></span> : <span key="t" className="flex flex-wrap items-center gap-4"><State tone="warn">вимкнено</State><button className="link" onClick={() => setOn(true)}>Увімкнути</button></span>]]} />
      <details className="mt-5"><summary className="link w-fit">Змінити пароль</summary><div className="mt-4 max-w-md"><Form label="Змінити пароль" done="Пароль змінено, інші сеанси завершено" submit={async (f, form) => { await api.post("/auth/password", { current: f.get("current"), new: f.get("new") }); form.reset(); }}><Field label="Поточний пароль"><input name="current" type="password" className="field" autoComplete="current-password" required /></Field><Field label="Новий пароль" hint="Щонайменше 12 символів"><input name="new" type="password" className="field" autoComplete="new-password" minLength={12} required /></Field></Form></div></details>
      <Modal title="Двофакторний вхід" open={on} close={() => { setOn(false); setSetup(undefined); }}>
        {!setup ? <Form label="Продовжити" submit={async (f) => setSetup(await api.post("/auth/totp/start", { password: f.get("password") }))}><Field label="Ваш пароль"><input name="password" type="password" className="field" autoComplete="current-password" required /></Field></Form>
          : <div className="space-y-4"><p>Відскануйте код у застосунку-автентифікаторі.</p>{/* eslint-disable-next-line @next/next/no-img-element */}<img src={setup.qr} alt="QR-код для автентифікатора" className="rounded bg-white" width={220} height={220} /><p className="flex flex-wrap items-center gap-3 text-sm"><span className="hash break-all">{setup.secret}</span><Copy text={setup.secret} /></p>
            <Form label="Увімкнути" submit={(f) => api.post<Me>("/auth/totp/enable", { code: f.get("code") })} onDone={() => { setOn(false); setSetup(undefined); refresh(); }}><Field label="Код із застосунку"><input name="code" className="field hash !w-36" inputMode="numeric" autoComplete="one-time-code" required /></Field></Form></div>}
      </Modal>
      <Modal title="Вимкнути двофакторний вхід" open={off} close={() => setOff(false)}><Form danger label="Вимкнути" submit={(f) => api.post("/auth/totp/disable", { password: f.get("password"), code: f.get("code") })} onDone={() => { setOff(false); refresh(); }}><Field label="Ваш пароль"><input name="password" type="password" className="field" required /></Field><Field label="Код із застосунку"><input name="code" className="field hash !w-36" inputMode="numeric" required /></Field></Form></Modal>
    </Panel>
  );
}

function Users() {
  const { me } = useMe(), q = useApi<Me[]>("/users"), [open, setOpen] = useState(false);
  return (
    <Panel title="Користувачі" aside={<button className="btn-quiet" onClick={() => setOpen(true)}>Додати користувача</button>}>
      <Load q={q}>{(l) => <Scroll><table className="tbl"><thead><tr><th>Ім&apos;я</th><th>Пошта</th><th>Роль</th><th>2FA</th><th>Останній вхід</th><th>Доступ</th></tr></thead><tbody>{l.map((u) => <tr key={u.id}><td>{u.name}</td><td>{u.email}</td><td><select aria-label={`Роль: ${u.name}`} className="field !w-auto !py-1" value={u.role} disabled={u.id === me.id} onChange={async (e) => { await api.patch(`/users/${u.id}`, { role: e.target.value }); void q.mutate(); }}><option value="admin">Адміністратор</option><option value="analyst">Аналітик</option><option value="auditor">Аудитор</option></select></td><td>{u.totp_enabled ? "так" : "ні"}</td><td className="whitespace-nowrap">{dateTime(u.last_login_at)}</td><td>{u.id === me.id ? "це ви" : <Action className="link" run={async () => { await api.patch(`/users/${u.id}`, { is_active: !u.is_active }); void q.mutate(); }}>{u.is_active ? "Заблокувати" : "Розблокувати"}</Action>}</td></tr>)}</tbody></table></Scroll>}</Load>
      <Modal title="Новий користувач" open={open} close={() => setOpen(false)}><Form label="Додати користувача" submit={(f) => api.post("/users", Object.fromEntries(f))} onDone={() => { setOpen(false); void q.mutate(); }}>
        <Field label="Ім'я"><input name="name" className="field" required /></Field><Field label="Електронна пошта"><input name="email" type="email" className="field" required /></Field>
        <Field label="Роль" hint="Аналітик працює зі справами й активами. Аудитор лише переглядає."><select name="role" className="field" defaultValue="analyst"><option value="analyst">Аналітик</option><option value="auditor">Аудитор</option><option value="admin">Адміністратор</option></select></Field>
        <Field label="Тимчасовий пароль" hint="Щонайменше 12 символів. Попросіть змінити після першого входу."><input name="password" type="text" className="field hash" minLength={12} required autoComplete="off" /></Field>
      </Form></Modal>
    </Panel>
  );
}
