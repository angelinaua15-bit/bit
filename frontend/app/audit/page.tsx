"use client";
import { useState } from "react";
import { api, useApi } from "@/lib/api";
import { dateTime, nf } from "@/lib/format";
import { Action, Empty, Load, Notice, Page, Pager, Panel, Scroll } from "@/components/ui";

interface Ev { id: number; at: string; actor: string; action: string; object_type: string | null; object_id: string | null; details: Record<string, unknown>; ip: string | null; hash: string }
const GROUPS: [string, string][] = [["", "Усі дії"], ["auth", "Вхід"], ["evidence", "Докази"], ["case", "Справи"], ["authorization", "Повноваження"], ["ownership", "Доказ володіння"], ["asset", "Активи"], ["tx", "Перекази"], ["ai", "ШІ"], ["report", "Звіти"], ["settings", "Налаштування"], ["user", "Користувачі"]];

export default function Audit() {
  const [f, setF] = useState({ action: "", actor: "" }), [offset, setOffset] = useState(0), [v, setV] = useState<{ ok: boolean; checked: number; broken_at?: number }>();
  const p = new URLSearchParams({ offset: String(offset), limit: "50" });
  if (f.action) p.set("action", f.action + "."); if (f.actor) p.set("actor", f.actor);
  const q = useApi<{ total: number; items: Ev[] }>(`/audit?${p}`, { keepPreviousData: true });
  return (
    <Page title="Журнал аудиту" intro="Кожен запис містить геш попереднього, тому непомітно змінити або видалити запис усередині журналу неможливо. База даних відхиляє будь-які правки цієї таблиці." actions={<Action className="btn-main" run={async () => setV(await api.get("/audit/verify"))}>Перевірити ланцюг</Action>}>
      {v && (v.ok ? <Notice tone="good" title={`Ланцюг цілий. Перевірено записів: ${nf.format(v.checked)}`} /> : <Notice tone="bad" title={`Ланцюг порушено на записі №${v.broken_at}`}>Записи до нього цілі. Порівняйте базу з резервною копією.</Notice>)}
      <Panel>
        <div className="mb-4 flex flex-wrap gap-3"><select aria-label="Група дій" className="field !w-auto" value={f.action} onChange={(e) => { setF({ ...f, action: e.target.value }); setOffset(0); }}>{GROUPS.map(([k, n]) => <option key={k} value={k}>{n}</option>)}</select><input aria-label="Хто" placeholder="Пошта користувача" className="field !w-64" value={f.actor} onChange={(e) => { setF({ ...f, actor: e.target.value }); setOffset(0); }} /></div>
        <Load q={q}>{(d) => d.items.length ? <Scroll><table className="tbl"><thead><tr><th>№</th><th>Час</th><th>Хто</th><th>Дія</th><th>Подробиці</th><th>Геш</th></tr></thead><tbody>{d.items.map((e) => <tr key={e.id}><td className="tabular-nums">{e.id}</td><td className="whitespace-nowrap">{dateTime(e.at)}</td><td>{e.actor}{e.ip && <><br /><span className="text-soft">{e.ip}</span></>}</td><td className="hash whitespace-nowrap">{e.action}</td><td className="max-w-md min-w-60 break-words text-soft">{Object.entries(e.details).map(([k, x]) => `${k}: ${typeof x === "object" ? JSON.stringify(x) : x}`).join("; ") || "—"}</td><td className="hash" title={e.hash}>{e.hash.slice(0, 12)}</td></tr>)}</tbody></table></Scroll> : <Empty>За цими фільтрами записів немає.</Empty>}</Load>
        <Pager offset={offset} limit={50} total={q.data?.total ?? 0} set={setOffset} />
      </Panel>
    </Page>
  );
}
