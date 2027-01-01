"use client";
import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { ApiError, type Assumption, type Fact, type Finding } from "@/lib/api";
import { short } from "@/lib/format";

export function Page({ title, intro, actions, back, children }: { title: ReactNode; intro?: ReactNode; actions?: ReactNode; back?: { href: string; label: string }; children: ReactNode }) {
  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-x-6 gap-y-4">
        <div className="min-w-0 max-w-3xl flex-1 basis-80">
          {back && <Link href={back.href} className="link mb-2 inline-block text-sm">{back.label}</Link>}
          <h1 className="break-words">{title}</h1>
          {intro && <div className="mt-2 max-w-2xl text-soft">{intro}</div>}
        </div>
        {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
      </header>
      {children}
    </div>
  );
}

export function Panel({ title, aside, children, className = "" }: { title?: ReactNode; aside?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`min-w-0 rounded-lg bg-surface p-5 ${className}`}>
      {(title || aside) && (
        <div className="mb-4 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-2">
          {title && <h2>{title}</h2>}
          {aside && <div className="text-sm text-soft">{aside}</div>}
        </div>
      )}
      {children}
    </section>
  );
}

export const Scroll = ({ children }: { children: ReactNode }) => <div className="-mx-5 overflow-x-auto px-5" tabIndex={0}>{children}</div>;

export function KV({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-1 text-sm sm:grid-cols-[minmax(8rem,auto)_1fr]">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="pt-2 text-soft sm:border-b sm:border-line/50 sm:py-2 sm:pr-6">{k}</dt>
          <dd className="min-w-0 border-b border-line/50 pb-2 break-words sm:py-2">{v ?? "—"}</dd>
        </div>
      ))}
    </dl>
  );
}

const TONES = { good: "text-good", bad: "text-bad", warn: "text-gold", info: "text-[#a3adff]", mute: "text-soft" } as const;
const ICONS = { good: "M3 8.5l3.2 3.2L13 5", bad: "M4 4l8 8M12 4l-8 8", warn: "M8 3.5v5.5M8 12v.5", info: "M8 7.5v5M8 3.8v.5", mute: "M3.5 8h9" } as const;
export type Tone = keyof typeof TONES;

export function State({ tone, children }: { tone: Tone; children: ReactNode }) {
  return (
    <span className={`inline-flex items-center gap-1.5 text-sm font-medium ${TONES[tone]}`}>
      <svg viewBox="0 0 16 16" className="size-3.5 shrink-0" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden><path d={ICONS[tone]} /></svg>
      {children}
    </span>
  );
}

export function Notice({ tone = "info", title, children, action }: { tone?: Tone; title?: ReactNode; children?: ReactNode; action?: ReactNode }) {
  const edge = { good: "border-good", bad: "border-bad", warn: "border-gold", info: "border-volt", mute: "border-line" }[tone];
  return (
    <div role={tone === "bad" ? "alert" : undefined} className={`border-l-4 ${edge} bg-raised/60 px-4 py-3`}>
      {title && <p className="font-semibold">{title}</p>}
      {children && <div className={title ? "mt-1 text-soft" : ""}>{children}</div>}
      {action && <div className="mt-3">{action}</div>}
    </div>
  );
}

export function Failure({ error, retry }: { error: unknown; retry?: () => void }) {
  return <Notice tone="bad" title={error instanceof Error ? error.message : "Не вдалося завантажити дані"} action={retry && <button className="btn-quiet" onClick={retry}>Спробувати ще раз</button>} />;
}

export const Loading = ({ label = "Завантаження даних" }: { label?: string }) => (
  <div role="status" className="flex items-center gap-3 py-6 text-soft">
    <span className="size-4 animate-spin rounded-full border-2 border-line border-t-volt" aria-hidden />
    {label}
  </div>
);

export const Empty = ({ children, action }: { children: ReactNode; action?: ReactNode }) => (
  <div className="py-6 text-soft"><p className="max-w-prose">{children}</p>{action && <div className="mt-4">{action}</div>}</div>
);

/** Показує завантаження, помилку або дані, щоб сторінки не забували жодного зі станів. */
export function Load<T>({ q, children, label }: { q: { data?: T; error?: unknown; mutate?: () => unknown }; children: (d: T) => ReactNode; label?: string }) {
  if (q.data !== undefined) return <>{children(q.data)}</>;
  if (q.error) return <Failure error={q.error} retry={() => void q.mutate?.()} />;
  return <Loading label={label} />;
}

export function Copy({ text, label = "Скопіювати" }: { text: string; label?: string }) {
  const [state, set] = useState<"idle" | "ok" | "fail">("idle");
  return (
    <button type="button" className="btn-quiet !px-2.5 !py-1 !text-xs" onClick={async () => {
      try { await navigator.clipboard.writeText(text); set("ok"); } catch { set("fail"); }
      setTimeout(() => set("idle"), 1800);
    }}>{state === "ok" ? "Скопійовано" : state === "fail" ? "Не вдалося" : label}</button>
  );
}

export function Ref({ kind, id, full }: { kind: "address" | "tx" | "block"; id: string; full?: boolean }) {
  return <Link className={`link hash ${full ? "break-all" : "whitespace-nowrap"}`} href={`/${kind}/${id}`} title={id}>{full ? id : short(id)}</Link>;
}

export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return <label className="block"><span className="mb-1.5 block text-sm font-medium">{label}</span>{children}{hint && <span className="mt-1.5 block text-sm text-soft">{hint}</span>}</label>;
}

/** Форма, що сама веде стан надсилання та показує відповідь сервера. */
export function Form({ submit, label, children, onDone, danger, done, disabled }: { submit: (f: FormData, form: HTMLFormElement) => Promise<unknown>; label: string; children?: ReactNode; onDone?: () => void; danger?: boolean; done?: string; disabled?: boolean }) {
  const [busy, setBusy] = useState(false), [error, setError] = useState<string>(), [ok, setOk] = useState(false);
  async function go(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    setBusy(true); setError(undefined); setOk(false);
    try { await submit(new FormData(form), form); setOk(true); onDone?.(); } catch (x) { setError(x instanceof Error ? x.message : "Не вдалося виконати дію"); } finally { setBusy(false); }
  }
  return (
    <form onSubmit={go} className="space-y-4">
      {children}
      {error && <Notice tone="bad">{error}</Notice>}
      <div className="flex flex-wrap items-center gap-3">
        <button className={danger ? "btn-danger" : "btn-main"} disabled={busy || disabled}>{busy ? "Виконується…" : label}</button>
        {ok && done && <State tone="good">{done}</State>}
      </div>
    </form>
  );
}

export function Action({ run, children, className = "btn-quiet", disabled }: { run: () => Promise<unknown>; children: ReactNode; className?: string; disabled?: boolean }) {
  const [busy, setBusy] = useState(false), [error, setError] = useState<string>();
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <button type="button" className={className} disabled={busy || disabled} onClick={async () => {
        setBusy(true); setError(undefined);
        try { await run(); } catch (x) { setError(x instanceof ApiError ? x.message : "Не вдалося виконати дію"); } finally { setBusy(false); }
      }}>{busy ? "Виконується…" : children}</button>
      {error && <span role="alert" className="text-sm text-bad">{error}</span>}
    </span>
  );
}

export function Modal({ title, open, close, children }: { title: string; open: boolean; close: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { const el = ref.current; if (open && !el?.open) el?.showModal(); if (!open && el?.open) el.close(); }, [open]);
  return (
    <dialog ref={ref} onClose={close} className="m-auto w-[min(36rem,calc(100vw-2rem))] rounded-lg border border-line bg-surface p-6 text-ice backdrop:bg-ground/80">
      <div className="mb-5 flex items-start justify-between gap-4"><h2>{title}</h2><button type="button" onClick={close} className="link shrink-0 text-sm">Закрити</button></div>
      {open && children}
    </dialog>
  );
}

const CONF = { low: ["низька", 1], medium: ["середня", 2], high: ["висока", 3] } as const;
export function Confidence({ level }: { level: keyof typeof CONF }) {
  const [word, n] = CONF[level];
  return <span className="inline-flex items-center gap-2 whitespace-nowrap text-sm text-soft"><span className="flex gap-0.5" aria-hidden>{[1, 2, 3].map((i) => <i key={i} className={`h-2.5 w-1.5 rounded-[1px] ${i <= n ? "bg-gold" : "bg-line"}`} />)}</span>Упевненість: {word}</span>;
}

/** Факти й припущення завжди показані окремо: це головне правило платформи. */
export function Claims({ facts, assumptions }: { facts: Fact[]; assumptions: Assumption[] }) {
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <section className="min-w-0 rounded-lg border-t-4 border-volt bg-surface p-5">
        <h2>Підтверджено блокчейном</h2>
        <ul className="mt-3 space-y-3">{facts.map((f, i) => <li key={i}>{f.text} {f.ref && <Ref kind="tx" id={f.ref} />}</li>)}</ul>
      </section>
      <section className="min-w-0 rounded-lg border-t-4 border-dashed border-gold bg-surface p-5">
        <h2>Припущення аналітики</h2>
        {assumptions.length ? (
          <ul className="mt-3 space-y-4">{assumptions.map((a, i) => <li key={i}><p>{a.text}</p><p className="mt-1 text-sm text-soft">{a.basis}</p><Confidence level={a.confidence} /></li>)}</ul>
        ) : <p className="mt-3 text-soft">Евристики не знайшли нічого, що варто припускати.</p>}
      </section>
    </div>
  );
}

const LEVEL: Record<Finding["level"], Tone> = { info: "info", warning: "warn", serious: "warn", critical: "bad" };
export const Findings = ({ items }: { items: Finding[] }) => <ul className="space-y-2">{items.map((f, i) => <li key={i}><State tone={LEVEL[f.level]}><span className="font-normal text-ice">{f.text}</span></State></li>)}</ul>;

export function Tabs<T extends string>({ value, set, items }: { value: T; set: (v: T) => void; items: [T, string][] }) {
  return (
    <div role="tablist" className="flex gap-1 overflow-x-auto border-b border-line">
      {items.map(([k, label]) => <button key={k} role="tab" aria-selected={k === value} onClick={() => set(k)} className={`-mb-px border-b-2 px-3 py-2 text-sm font-medium whitespace-nowrap ${k === value ? "border-volt text-ice" : "border-transparent text-soft hover:text-ice"}`}>{label}</button>)}
    </div>
  );
}

export function Pager({ offset, limit, total, set }: { offset: number; limit: number; total: number; set: (n: number) => void }) {
  if (total <= limit) return null;
  return (
    <div className="mt-4 flex items-center gap-3 text-sm text-soft">
      <button className="btn-quiet" disabled={!offset} onClick={() => set(Math.max(0, offset - limit))}>Назад</button>
      <span>{offset + 1}–{Math.min(offset + limit, total)} із {total}</span>
      <button className="btn-quiet" disabled={offset + limit >= total} onClick={() => set(offset + limit)}>Далі</button>
    </div>
  );
}
