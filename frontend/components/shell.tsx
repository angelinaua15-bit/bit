"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useState, type FormEvent, type ReactNode } from "react";
import { api, ApiError, useApi, type Me, type Role, type Status } from "@/lib/api";
import { nf } from "@/lib/format";
import { Loading, Failure } from "./ui";

const Ctx = createContext<{ me: Me; refresh: () => void } | null>(null);
export const useMe = () => useContext(Ctx)!;
export const can = (me: Me, role: Role) => ({ auditor: 0, analyst: 1, admin: 2 })[me.role] >= ({ auditor: 0, analyst: 1, admin: 2 })[role];
export const useStatus = () => useApi<Status>("/status", { refreshInterval: 20_000, dedupingInterval: 5_000 });

const NAV: [string, [string, string][]][] = [
  ["Дослідження", [["/", "Огляд"], ["/research", "Історія та порівняння"], ["/ai", "Помічник ШІ"]]],
  ["Відновлення", [["/cases", "Справи й докази"], ["/wallets", "Гаманці"], ["/clients", "Клієнти"]]],
  ["Активи", [["/assets", "Реєстр активів"], ["/transactions", "Транзакції"]]],
  ["Контроль", [["/reports", "Звіти"], ["/audit", "Журнал аудиту"], ["/settings", "Налаштування"]]],
];

export function Mark({ className = "" }: { className?: string }) {
  return (
    <span className={`flex items-center gap-3 ${className}`}>
      <svg viewBox="0 0 32 32" className="size-8 shrink-0" aria-hidden><rect width="32" height="32" rx="4" fill="#2700ee" /><path d="M7 24V8h4v12h7v4z" fill="#fff" /><rect x="21" y="8" width="4" height="4" fill="#fff" /><rect x="21" y="14" width="4" height="4" fill="#fff" opacity=".55" /><rect x="21" y="20" width="4" height="4" fill="#fff" opacity=".25" /></svg>
      <span className="font-display text-[13px] leading-tight font-semibold">LOST BITCOIN<br />RESEARCH</span>
    </span>
  );
}

export function Search({ big }: { big?: boolean }) {
  const router = useRouter(), [q, setQ] = useState(""), [busy, setBusy] = useState(false), [error, setError] = useState<string>();
  async function go(e: FormEvent) {
    e.preventDefault();
    if (!q.trim()) return;
    setBusy(true); setError(undefined);
    try {
      const r = await api.get<{ kind: string; ref: string }>(`/chain/search?q=${encodeURIComponent(q.trim())}`);
      router.push(`/${r.kind}/${r.ref}`); setQ("");
    } catch (x) { setError((x as ApiError).message); } finally { setBusy(false); }
  }
  return (
    <form onSubmit={go} role="search" className="relative w-full">
      <div className="flex gap-2">
        <input aria-label="Пошук у блокчейні" className={`field hash min-w-0 ${big ? "!py-3 !text-base" : ""}`} placeholder="Адреса, txid, геш або висота блока" value={q} onChange={(e) => { setQ(e.target.value); setError(undefined); }} spellCheck={false} autoComplete="off" />
        <button className="btn-main" disabled={busy}>{busy ? "Шукаємо…" : "Знайти"}</button>
      </div>
      {error && <p role="alert" className="absolute top-full right-0 left-0 z-20 mt-1 rounded-md border border-bad/50 bg-raised px-3 py-2 text-sm">{error}</p>}
    </form>
  );
}

function Connection() {
  const { data, error } = useStatus();
  if (!data && !error) return <span className="text-sm text-soft">Перевіряємо зв'язок</span>;
  const src = data?.core.ok ? data.core : data?.esplora.ok ? data.esplora : null, regtest = data && data.network !== "main";
  return (
    <Link href="/settings" className="flex items-center gap-2 text-sm hover:underline">
      <i className={`size-2.5 rounded-full ${src ? "bg-good" : "bg-bad"}`} aria-hidden />
      <span>{src ? <>Блок {nf.format(src.height ?? 0)}<span className="text-soft">, {data?.core.ok ? "власний вузол" : src.host}{regtest && `, ${data.network}`}</span></> : error ? "Сервер недоступний" : "Немає джерела блокчейну"}</span>
    </Link>
  );
}

function Sidebar({ path }: { path: string }) {
  const { me } = useMe();
  return (
    <nav aria-label="Розділи" className="flex h-full flex-col gap-6 overflow-y-auto p-5">
      <Link href="/"><Mark /></Link>
      {NAV.map(([group, items]) => (
        <div key={group}>
          <p className="mb-1 px-3 text-sm text-soft">{group}</p>
          {items.map(([href, label]) => {
            const on = href === "/" ? path === "/" : path.startsWith(href) || (href === "/cases" && path.startsWith("/evidence"));
            return <Link key={href} href={href} aria-current={on ? "page" : undefined} className={`block rounded-md px-3 py-1.5 font-medium ${on ? "bg-brand text-white" : "text-ice/85 hover:bg-raised"}`}>{label}</Link>;
          })}
        </div>
      ))}
      <div className="mt-auto border-t border-line pt-4 text-sm">
        <p className="truncate font-medium">{me.name}</p>
        <p className="text-soft">{{ admin: "Адміністратор", analyst: "Аналітик", auditor: "Аудитор" }[me.role]}</p>
        <button className="link mt-1" onClick={async () => { await api.post("/auth/logout").catch(() => null); location.href = "/login"; }}>Вийти</button>
      </div>
    </nav>
  );
}

export function Shell({ children }: { children: ReactNode }) {
  const path = usePathname(), open = path === "/login" || path === "/setup";
  return open ? <>{children}</> : <Private path={path}>{children}</Private>;
}

function Private({ path, children }: { path: string; children: ReactNode }) {
  const router = useRouter(), { data: me, error, mutate } = useApi<Me>("/auth/me"), [menu, setMenu] = useState(false);
  useEffect(() => { if (error?.status === 401) router.replace(`/login?next=${encodeURIComponent(path)}`); }, [error, router, path]);
  useEffect(() => setMenu(false), [path]);
  if (!me) return <div className="mx-auto max-w-lg p-8">{error && error.status !== 401 ? <Failure error={error} retry={() => void mutate()} /> : <Loading label="Перевіряємо сеанс" />}</div>;
  return (
    <Ctx.Provider value={{ me, refresh: () => void mutate() }}>
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:bg-brand focus:p-3">До вмісту</a>
      <div className="lg:grid lg:grid-cols-[15.5rem_minmax(0,1fr)]">
        <aside className="sticky top-0 hidden h-dvh border-r border-line bg-surface lg:block"><Sidebar path={path} /></aside>
        {menu && <div className="fixed inset-0 z-40 lg:hidden"><button className="absolute inset-0 bg-ground/80" aria-label="Закрити меню" onClick={() => setMenu(false)} /><div className="relative h-full w-72 max-w-[85vw] border-r border-line bg-surface"><Sidebar path={path} /></div></div>}
        <div className="min-w-0">
          <div className="sticky top-0 z-30 flex flex-wrap items-center gap-x-5 gap-y-3 border-b border-line bg-ground px-4 py-3 sm:px-8">
            <button className="btn-quiet lg:hidden" onClick={() => setMenu(true)}>Меню</button>
            <div className="order-last w-full md:order-none md:w-auto md:max-w-xl md:flex-1"><Search /></div>
            <div className="ml-auto"><Connection /></div>
          </div>
          <main id="main" className="mx-auto max-w-6xl px-4 py-8 sm:px-8">{children}</main>
        </div>
      </div>
    </Ctx.Provider>
  );
}
