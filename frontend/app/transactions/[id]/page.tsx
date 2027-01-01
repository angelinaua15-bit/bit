"use client";
import Link from "next/link";
import { use, useState } from "react";
import { api, useApi, type Draft } from "@/lib/api";
import { btc, dateTime, dec, nf } from "@/lib/format";
import { can, useMe, useStatus } from "@/components/shell";
import { TX_STATUS } from "@/components/tx-status";
import { Action, Copy, Field, Form, KV, Load, Modal, Notice, Page, Panel, Ref, Scroll, State } from "@/components/ui";

const ORDER = ["draft", "approved", "signed", "broadcast", "confirmed"] as const;

export default function TxDraft({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params), { me } = useMe(), status = useStatus(), [cancel, setCancel] = useState(false);
  const q = useApi<Draft>(`/transactions/${id}`, { refreshInterval: (d) => (d?.status === "broadcast" ? 10_000 : 0) }), done = (t: Draft) => void q.mutate(t, false), write = can(me, "analyst");
  return <Load q={q}>{(t) => {
    const at = ORDER.indexOf(t.status as (typeof ORDER)[number]), steps: [string, string | null | undefined, string | undefined][] = [["Чернетка", t.created_at, t.created_by_name], ["Затвердження", t.approved_at, t.approved_by_name], ["Підпис власника", t.signed_at, undefined], ["Надсилання", t.broadcast_at, t.broadcast_by_name], ["Підтвердження", t.block_height ? `блок ${nf.format(t.block_height)}` : null, undefined]];
    return (
      <Page title={`Переказ ${btc(t.amount)}`} back={{ href: "/transactions", label: "Усі транзакції" }} intro={<State tone={TX_STATUS[t.status][0]}>{TX_STATUS[t.status][1]}</State>} actions={write && ["draft", "approved", "signed"].includes(t.status) && <button className="btn-danger" onClick={() => setCancel(true)}>Скасувати переказ</button>}>
        {t.status === "rejected" ? <Notice tone="mute" title="Переказ скасовано">{t.reject_reason}</Notice> : <ol className="grid gap-x-1 gap-y-3 sm:grid-cols-5">{steps.map(([name, when, who], i) => <li key={name} aria-current={i === at ? "step" : undefined} className={`border-t-4 pt-2 ${i <= at ? "border-brand" : "border-line"}`}><p className={i <= at ? "font-semibold" : "text-soft"}>{i + 1}. {name}</p><p className="text-sm text-soft">{when ? (when.startsWith("блок") ? when : dateTime(when)) : ""}{who && <><br />{who}</>}</p></li>)}</ol>}
        {write && t.status === "draft" && <Panel title="Затвердити переказ"><p className="mb-4 max-w-prose text-soft">Звірте адресу отримувача з незалежним джерелом, наприклад телефоном із власником.{status.data?.second_approver && " Затвердити має не автор чернетки, а інша людина."}</p><Confirm t={t} path="approve" label="Затвердити" done={done} /></Panel>}
        {write && t.status === "approved" && t.psbt && <Panel title="Підпис власника"><div className="space-y-6">
          <div><p className="max-w-prose">Передайте PSBT власнику. Він відкриває файл у Sparrow, Electrum, Bitcoin Core або апаратному гаманці, звіряє адресу та суму й підписує.</p><div className="mt-3 flex flex-wrap gap-2"><Action className="btn-main" run={() => api.download("GET", `/transactions/${id}/psbt`, `${id.slice(0, 8)}.psbt`)}>Завантажити PSBT</Action><Copy text={t.psbt} label="Скопіювати Base64" /></div></div>
          <Signed id={id} done={done} /></div></Panel>}
        {write && t.status === "signed" && <Panel title="Надіслати в мережу Bitcoin"><p className="mb-4 max-w-prose text-soft">Усі підписи дійсні, а транзакція збігається із затвердженою. Після надсилання скасувати переказ неможливо.</p>
          {status.data?.broadcast_enabled ? <Confirm t={t} path="broadcast" label={`Надіслати ${btc(t.amount)}`} done={done} danger /> : <Notice tone="info" title="Надсилання вимкнено в налаштуваннях сервера" />}
          <div className="mt-4"><Action run={() => api.download("GET", `/transactions/${id}/raw`, `${t.txid}.txt`)}>Завантажити підписану транзакцію</Action></div></Panel>}
        <Panel title="Умови"><KV rows={[["Звідки", <span key="f"><Link className="link" href={`/assets/${t.asset_id}`}>{t.asset_label}</Link><br /><span className="hash break-all">{t.source}</span></span>], ["Отримувач", <span key="d" className="hash break-all">{t.destination}</span>], ["Сума", btc(t.amount)], ["Комісія", `${nf.format(t.fee)} сат, ${dec(t.fee_rate)} сат/vB`], ["Решта на вихідну адресу", t.change ? btc(t.change) : "немає"], ["Призначення", t.purpose], ["Txid", t.txid ? <Ref key="x" kind="tx" id={t.txid} full /> : "з'явиться після підпису"]]} /></Panel>
        <Panel title="Виходи, які буде витрачено"><Scroll><table className="tbl"><thead><tr><th>Вихід</th><th className="num">Сума</th></tr></thead><tbody>{t.inputs?.map((i) => <tr key={i.txid + i.vout}><td><Ref kind="tx" id={i.txid} /><span className="hash">:{i.vout}</span></td><td className="num">{btc(i.value)}</td></tr>)}</tbody></table></Scroll></Panel>
        <Modal title="Скасувати переказ" open={cancel} close={() => setCancel(false)}><Form danger label="Скасувати переказ" submit={async (f) => done(await api.post<Draft>(`/transactions/${id}/reject`, { reason: f.get("r") }))} onDone={() => setCancel(false)}>{t.status === "signed" && <Notice tone="warn">Підписана транзакція лишається дійсною: той, хто має її копію, зможе надіслати її сам, доки виходи не витрачено.</Notice>}<Field label="Причина"><textarea name="r" className="field min-h-20" required minLength={3} /></Field></Form></Modal>
      </Page>
    );
  }}</Load>;
}

function Confirm({ t, path, label, done, danger }: { t: Draft; path: string; label: string; done: (t: Draft) => void; danger?: boolean }) {
  const { me } = useMe();
  return <div className="max-w-md"><Form danger={danger} label={label} submit={async (f) => done(await api.post<Draft>(`/transactions/${t.id}/${path}`, { password: f.get("password"), code: f.get("code") || null, destination_tail: f.get("tail") }))}>
    <Field label="Останні 6 символів адреси отримувача"><input name="tail" className="field hash !w-36" maxLength={6} minLength={6} required autoComplete="off" spellCheck={false} /></Field>
    <Field label="Ваш пароль"><input name="password" type="password" className="field" required autoComplete="current-password" /></Field>
    {me.totp_enabled && <Field label="Код з автентифікатора"><input name="code" className="field hash !w-36" inputMode="numeric" autoComplete="one-time-code" required /></Field>}
  </Form></div>;
}

function Signed({ id, done }: { id: string; done: (t: Draft) => void }) {
  return <Form label="Перевірити підписи" submit={async (f) => {
    const file = f.get("file") as File | null;
    let signed = String(f.get("text") ?? "").trim();
    if (file?.size) {
      const b = new Uint8Array(await file.arrayBuffer());
      signed = b[0] === 0x70 && b[4] === 0xff ? Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("") : new TextDecoder().decode(b).trim();
    }
    if (!signed) throw new Error("Додайте підписаний файл або вставте його вміст");
    done(await api.post<Draft>(`/transactions/${id}/signed`, { signed }));
  }}>
    <Field label="Підписаний файл" hint="PSBT або готова транзакція"><input name="file" type="file" className="field" /></Field>
    <Field label="Або вміст у Base64 чи hex"><textarea name="text" className="field hash min-h-20" spellCheck={false} /></Field>
  </Form>;
}
