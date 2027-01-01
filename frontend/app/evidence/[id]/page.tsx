"use client";
import Link from "next/link";
import { use, useState } from "react";
import { api, useApi, type Evidence, type Wallet } from "@/lib/api";
import { bytes, date, dateTime, dec, nf, NETWORK, short } from "@/lib/format";
import { can, useMe } from "@/components/shell";
import { Action, Copy, Failure, Field, Findings, Form, KV, Load, Loading, Modal, Notice, Page, Pager, Panel, Scroll, State } from "@/components/ui";

const show = (v: unknown): string => v === null || v === undefined || v === "" ? "—" : typeof v === "boolean" ? (v ? "так" : "ні") : Array.isArray(v) ? v.join(", ") || "—" : typeof v === "number" ? nf.format(v) : String(v);

export default function EvidencePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params), { me } = useMe(), [exp, setExp] = useState(false), [check, setCheck] = useState<{ ok: boolean; detail: string }>();
  const q = useApi<Evidence>(`/evidence/${id}`, { refreshInterval: (d) => (d?.status === "pending" ? 1500 : 0) });
  return <Load q={q}>{(e) => {
    const a = e.analysis, w = a?.wallet, entries = a?.metadata.entries as { name: string; size: number; modified: string | null }[] | undefined;
    return (
      <Page title={e.name} back={e.case_id ? { href: `/cases/${e.case_id}`, label: `${e.case_number}: ${e.case_title}` } : undefined} intro={e.title} actions={<>
        <Action className="btn-main" run={async () => { setCheck(await api.post(`/evidence/${id}/verify`)); void q.mutate(); }}>Перевірити SHA-256</Action>
        {can(me, "analyst") && <><button className="btn-quiet" onClick={() => setExp(true)}>Видати копію</button><Action run={async () => { await api.post(`/evidence/${id}/analyze`); void q.mutate(); }}>Аналізувати знову</Action></>}
      </>}>
        {check && <Notice tone={check.ok ? "good" : "bad"} title={check.detail} />}
        {e.expected_sha256 && e.expected_sha256 !== e.sha256 && <Notice tone="bad" title="Файл не той, на який очікували">Очікуваний геш: <span className="hash break-all">{e.expected_sha256}</span></Notice>}
        {e.status === "failed" && <Notice tone="bad" title={e.error ?? "Аналіз не вдався"} />}
        {e.status === "pending" && <Loading label="Аналізуємо файл" />}
        {w && <WalletPanel w={w} evidenceId={e.id} caseId={e.case_id} />}
        <Panel title="Файл"><KV rows={[
          ["SHA-256", <span key="s" className="flex flex-wrap items-center gap-3"><span className="hash break-all">{e.sha256}</span><Copy text={e.sha256} /></span>],
          ...(a ? [["SHA-1", <span key="1" className="hash break-all">{a.hashes.sha1}</span>], ["MD5", <span key="5" className="hash break-all">{a.hashes.md5}</span>]] as [string, React.ReactNode][] : []),
          ["Розмір", `${bytes(e.size)} (${nf.format(e.size)} байтів)`], ["Тип за вмістом", a?.title], ["Ентропія", a ? `${dec(a.entropy)} із 8 біт на байт` : "—"],
          ["Звідки", e.origin === "inbox" ? `тека доказів: ${e.origin_path}` : "завантажено через браузер"], ["Час зміни оригіналу", e.origin_mtime ? dateTime(e.origin_mtime) : "браузер його не передає"],
          ["Прийнято", dateTime(e.created_at)], ["Остання перевірка", e.verified_at ? <State key="v" tone={e.verified_ok ? "good" : "bad"}>{e.verified_ok ? "збігається" : "не збігається"}, {dateTime(e.verified_at)}</State> : "ще не проводилася"]]} /></Panel>
        {a && a.findings.length > 0 && <Panel title="Зауваження"><Findings items={a.findings} /></Panel>}
        {a && Object.keys(a.metadata).length > 0 && <Panel title="Метадані"><KV rows={Object.entries(a.metadata).filter(([k]) => k !== "entries").map(([k, v]) => [k, show(v)])} />
          {entries && entries.length > 0 && <div className="mt-5"><Scroll><table className="tbl"><thead><tr><th>Файл в архіві</th><th className="num">Розмір</th><th>Змінено</th></tr></thead><tbody>{entries.map((x, i) => <tr key={i}><td className="break-all">{x.name}</td><td className="num">{bytes(x.size)}</td><td>{x.modified ?? "—"}</td></tr>)}</tbody></table></Scroll></div>}</Panel>}
        <Custody id={e.id} />
        <Modal title="Видати копію оригіналу" open={exp} close={() => setExp(false)}>
          <div className="space-y-4"><p className="text-soft">Копію гаманця можна передати лише клієнтові з підтвердженим повноваженням. Видача записується в журнал аудиту.</p>
            <Form label="Завантажити копію" submit={(f) => api.download("POST", `/evidence/${id}/export`, e.name, { password: f.get("password"), code: f.get("code") || null })} onDone={() => setExp(false)}>
              <Field label="Ваш пароль"><input name="password" type="password" className="field" autoComplete="current-password" required /></Field>
              {me.totp_enabled && <Field label="Код з автентифікатора"><input name="code" className="field hash" inputMode="numeric" autoComplete="one-time-code" required /></Field>}
            </Form></div>
        </Modal>
      </Page>
    );
  }}</Load>;
}

function WalletPanel({ w, evidenceId, caseId }: { w: Wallet; evidenceId: string; caseId: string | null }) {
  const { me } = useMe(), [n, setN] = useState(0), [pick, setPick] = useState<Set<string>>(new Set()), [added, setAdded] = useState<string>();
  const d = w.details as { min_core?: string; feature?: string; best_block?: string; descriptors?: { descriptor: string; next_index: number }[]; flags?: string[]; client?: string; format_version?: number; seed_version?: number; wallet_type?: string };
  return (
    <>
      <Panel title="Гаманець" aside={w.name}>
        <div className="space-y-6">
          {w.warnings.length + w.findings.length > 0 && <Findings items={[...w.warnings, ...w.findings]} />}
          <KV rows={([["Приватні ключі", w.encrypted === null ? "визначить програма гаманця" : w.encrypted ? <State key="e" tone="good">зашифровано</State> : <State key="e" tone="warn">не зашифровано або відсутні</State>],
            ["Шифрування", w.encryption && `${w.encryption.cipher}, ${w.encryption.kdf}${w.encryption.iterations ? `, ${nf.format(w.encryption.iterations)} ітерацій` : ""}`],
            ["Мережа", w.network ? NETWORK[w.network] : "не визначено"], ["Найдавніший ключ", w.created ? date(w.created) : "невідомо"], ["Сумісність", d.min_core && `Bitcoin Core ${d.min_core}`], ["Програма", d.client], ["Версія формату", d.format_version ?? d.seed_version],
            ["Останній відомий блок", d.best_block && <Link key="b" className="link hash break-all" href={`/block/${d.best_block}`}>{d.best_block}</Link>], ["Прапорці", d.flags?.join(", ")], ["Цілісність", w.integrity === "ok" ? <State key="i" tone="good">без пошкоджень</State> : <State key="i" tone="bad">файл пошкоджено</State>]] as [string, React.ReactNode][]).filter(([, v]) => v)} />
        </div>
      </Panel>
      {w.recovery.length > 0 && <Panel title="Як відновити у власника"><ol className="list-decimal space-y-2 pl-5">{w.recovery.map((r) => <li key={r} className="max-w-prose">{r}</li>)}</ol><p className="mt-4 max-w-prose text-sm text-soft">Пароль і ключі вводить лише власник у своєму гаманці. Платформа їх не запитує й не підбирає.</p></Panel>}
      {w.addresses.length > 0 && <Panel title="Адреси з гаманця" aside={`знайдено ${nf.format(w.address_count)}${w.address_count > w.addresses.length ? `, показано ${nf.format(w.addresses.length)}` : ""}`}>
        <Scroll><table className="tbl"><thead><tr>{can(me, "analyst") && <th><span className="sr-only">Вибрати</span></th>}<th>Адреса</th><th>Мітка</th><th>Походження</th></tr></thead><tbody>{w.addresses.slice(n, n + 20).map((a) => <tr key={a.address}>{can(me, "analyst") && <td><input type="checkbox" aria-label={`Вибрати ${a.address}`} checked={pick.has(a.address)} onChange={() => { const s = new Set(pick); if (!s.delete(a.address)) s.add(a.address); setPick(s); }} /></td>}<td><Link className="link hash break-all" href={`/address/${a.address}`}>{a.address}</Link></td><td>{a.label ?? "—"}</td><td>{a.role}</td></tr>)}</tbody></table></Scroll>
        <Pager offset={n} limit={20} total={w.addresses.length} set={setN} />
        {can(me, "analyst") && <div className="mt-4 flex flex-wrap items-center gap-3"><Action className="btn-main" disabled={!pick.size} run={async () => { const r = await api.post<{ created: unknown[]; skipped: string[] }>("/assets", { items: [...pick].map((a) => ({ address: a, label: w.addresses.find((x) => x.address === a)?.label || `Із гаманця ${short(a, 6)}` })), evidence_id: evidenceId, case_id: caseId }); setAdded(`Додано в активи: ${r.created.length}${r.skipped.length ? `, уже були: ${r.skipped.length}` : ""}`); setPick(new Set()); }}>Додати вибрані в активи ({pick.size})</Action>{added && <State tone="good">{added}</State>}</div>}
      </Panel>}
      {d.descriptors && d.descriptors.length > 0 && <Panel title="Публічні дескриптори" aside="без приватних ключів"><ul className="space-y-3">{d.descriptors.map((x) => <li key={x.descriptor} className="flex flex-wrap items-start gap-3"><code className="hash min-w-0 flex-1 basis-60 break-all">{x.descriptor}</code><Copy text={x.descriptor} /></li>)}</ul></Panel>}
      {Object.keys(w.records).length > 0 && <Panel title="Записи в базі"><ul className="grid gap-x-8 gap-y-1 text-sm sm:grid-cols-2 lg:grid-cols-3">{Object.entries(w.records).map(([k, v]) => <li key={k} className="flex justify-between gap-3 border-b border-line/50 py-1"><span className="hash">{k}</span><span className="tabular-nums">{nf.format(v)}</span></li>)}</ul><p className="mt-3 text-sm text-soft">Лише кількість за типами. Вміст записів із ключами не показується й не зберігається в результатах.</p></Panel>}
    </>
  );
}

function Custody({ id }: { id: string }) {
  const q = useApi<{ items: { id: number; at: string; actor: string; action: string; hash: string }[] }>(`/audit?object_id=${id}&limit=100`);
  if (q.error) return <Failure error={q.error} />;
  return <Panel title="Ланцюг зберігання"><Load q={q}>{(d) => <Scroll><table className="tbl"><thead><tr><th>Час</th><th>Хто</th><th>Дія</th><th>Геш запису</th></tr></thead><tbody>{d.items.map((e) => <tr key={e.id}><td className="whitespace-nowrap">{dateTime(e.at)}</td><td>{e.actor}</td><td>{ACTIONS[e.action] ?? e.action}</td><td className="hash">{e.hash.slice(0, 16)}</td></tr>)}</tbody></table></Scroll>}</Load></Panel>;
}
const ACTIONS: Record<string, string> = { "evidence.acquired": "Прийнято", "evidence.analyzed": "Проаналізовано", "evidence.viewed": "Переглянуто", "evidence.verified": "Перевірено SHA-256", "evidence.exported": "Видано копію", "evidence.analysis_failed": "Аналіз не вдався" };
