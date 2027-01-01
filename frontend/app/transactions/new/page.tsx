"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { api, useApi, type Asset, type Draft } from "@/lib/api";
import { btc, count, dec, nf, short } from "@/lib/format";
import { Empty, Field, Form, KV, Load, Loading, Notice, Page, Panel } from "@/components/ui";

interface Preview { amount: number; fee: number; change: number; vsize: number; inputs: { txid: string; vout: number; value: number }[]; high_fee: boolean; destination: string }
interface Body { asset_id: string; destination: string; amount_sats: number | null; fee_rate: number; purpose: string; utxos: string[] | null }

export default function New() { return <Suspense fallback={<Loading />}><Draft_ /></Suspense>; }

function parseBtc(v: string): number {
  const m = v.trim().replace(/\s/g, "").replace(",", ".").match(/^(\d{1,8})(?:\.(\d{1,8}))?$/);
  if (!m) throw new Error("Вкажіть суму в BTC, не більше 8 знаків після коми");
  return Number(m[1]) * 1e8 + Number((m[2] ?? "").padEnd(8, "0"));
}

function Draft_() {
  const router = useRouter(), preset = useSearchParams().get("asset") ?? "", assets = useApi<Asset[]>("/assets"), fees = useApi<{ fast: number | null; medium: number | null; slow: number | null; minimum: number | null }>("/chain/fees");
  const [asset, setAsset] = useState(preset), [all, setAll] = useState(false), [manual, setManual] = useState(false), [pick, setPick] = useState<Set<string>>(new Set()), [pv, setPv] = useState<{ p: Preview; body: Body }>();
  const utxos = useApi<{ items: { txid: string; vout: number; value: number; confirmed: boolean }[] }>(manual && asset ? `/assets/${asset}/utxos?fresh=true` : null);
  const reset = () => setPv(undefined);
  return (
    <Page title="Новий переказ" back={{ href: "/transactions", label: "Усі транзакції" }} intro="Це лише чернетка. Кошти не рухаються, доки переказ не затвердять і власник не підпише його.">
      <Load q={assets}>{(l) => {
        const ok = l.filter((a) => a.ownership === "verified");
        if (!ok.length) return <Panel><Empty action={<Link className="btn-main" href="/assets">Перейти до активів</Link>}>Немає жодної адреси з доведеним володінням. Відкрийте актив і створіть запит на підпис.</Empty></Panel>;
        return <div className="grid items-start gap-4 lg:grid-cols-2">
          <Panel title="Дані переказу">
            <div onChange={reset}><Form label="Розрахувати" submit={async (f) => {
              const body: Body = { asset_id: asset, destination: String(f.get("destination")).trim(), amount_sats: all ? null : parseBtc(String(f.get("amount"))), fee_rate: Number(String(f.get("rate")).replace(",", ".")), purpose: String(f.get("purpose")), utxos: manual && pick.size ? [...pick] : null };
              if (!(body.fee_rate > 0)) throw new Error("Вкажіть ставку комісії");
              setPv({ p: await api.post<Preview>("/transactions/preview", body), body });
            }}>
              <Field label="Звідки"><select className="field" value={asset} required onChange={(e) => { setAsset(e.target.value); setPick(new Set()); }}><option value="">Виберіть актив</option>{ok.map((a) => <option key={a.id} value={a.id}>{a.label} ({short(a.address, 6)}){a.balance ? `, ${btc(a.balance.confirmed)}` : ""}</option>)}</select></Field>
              <Field label="Адреса отримувача"><input name="destination" className="field hash" required spellCheck={false} autoComplete="off" /></Field>
              <Field label="Сума, BTC"><input name="amount" className="field tabular-nums" inputMode="decimal" disabled={all} required={!all} placeholder={all ? "увесь доступний залишок" : ""} /></Field>
              <label className="flex items-center gap-2"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} />Переказати весь залишок</label>
              <Field label="Ставка комісії, сат/vB" hint={fees.data ? `Зараз: швидко ${dec(fees.data.fast)}, за годину ${dec(fees.data.medium)}, за добу ${dec(fees.data.slow)}. Мінімум ${dec(fees.data.minimum, 3)}.` : fees.error?.message}><input name="rate" className="field tabular-nums" inputMode="decimal" key={fees.data ? 1 : 0} defaultValue={fees.data?.medium ?? ""} required /></Field>
              <Field label="Призначення" hint="Навіщо цей переказ. Потрапить у журнал."><textarea name="purpose" className="field min-h-16" required minLength={3} /></Field>
              <label className="flex items-center gap-2"><input type="checkbox" checked={manual} disabled={!asset} onChange={(e) => setManual(e.target.checked)} />Вибрати виходи вручну</label>
              {manual && <Load q={utxos} label="Отримуємо виходи">{(u) => <ul className="max-h-60 divide-y divide-line/60 overflow-y-auto text-sm">{u.items.map((x) => { const k = `${x.txid}:${x.vout}`; return <li key={k}><label className="flex items-center gap-3 py-2"><input type="checkbox" disabled={!x.confirmed} checked={pick.has(k)} onChange={() => { const s = new Set(pick); if (!s.delete(k)) s.add(k); setPick(s); }} /><span className="hash">{short(x.txid)}:{x.vout}</span><span className="ml-auto tabular-nums">{x.confirmed ? btc(x.value) : "не підтверджено"}</span></label></li>; })}</ul>}</Load>}
            </Form></div>
          </Panel>
          <Panel title="Розрахунок">{pv ? <div className="space-y-5">
            <KV rows={[["Отримає", <b key="a">{btc(pv.p.amount)}</b>], ["На адресу", <span key="d" className="hash break-all">{pv.p.destination}</span>], ["Комісія", `${nf.format(pv.p.fee)} сат, ${dec(pv.p.fee / pv.p.vsize)} сат/vB`], ["Повернеться на вихідну адресу", pv.p.change ? btc(pv.p.change) : "нічого"], ["Буде витрачено", count(pv.p.inputs.length, "вихід", "виходи", "виходів")], ["Розмір", `близько ${nf.format(pv.p.vsize)} vB`]]} />
            {pv.p.high_fee && <Notice tone="warn" title="Комісія перевищує чверть суми">Перевірте ставку або дочекайтеся нижчих комісій.</Notice>}
            <Form label="Створити чернетку" submit={async () => { const t = await api.post<Draft>("/transactions", pv.body); router.push(`/transactions/${t.id}`); }} />
          </div> : <p className="text-soft">Заповніть дані й натисніть «Розрахувати». Суми беруться з поточного набору UTXO.</p>}</Panel>
        </div>;
      }}</Load>
    </Page>
  );
}
