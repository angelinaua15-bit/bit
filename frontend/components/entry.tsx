"use client";
import type { ReactNode } from "react";
import { EpochRuler } from "./charts";
import { Mark } from "./shell";

export function Entry({ title, children }: { title: string; children: ReactNode }) {
  return (
    <main className="mx-auto flex min-h-dvh max-w-5xl flex-col px-5 py-8 sm:px-10">
      <Mark />
      <div className="my-auto grid gap-12 py-12 md:grid-cols-[1.1fr_1fr] md:items-center">
        <div>
          <p className="font-display text-2xl leading-snug font-medium sm:text-3xl" style={{ textWrap: "balance" }}>Кожна монета має історію. Тут її читають за доказами.</p>
          <p className="mt-5 max-w-md text-soft">Дослідження блокчейну Bitcoin, форензика старих гаманців і відновлення активів для власників, які довели своє право.</p>
        </div>
        <div className="rounded-lg bg-surface p-6"><h1 className="mb-5 !text-lg">{title}</h1>{children}</div>
      </div>
      <EpochRuler caption="Епохи Bitcoin за винагородою майнера, від першого блока 3 січня 2009 року." />
    </main>
  );
}
