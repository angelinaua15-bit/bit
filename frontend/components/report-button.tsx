"use client";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { can, useMe } from "./shell";
import { Action } from "./ui";

export function ResearchActions({ kind, id }: { kind: "address" | "tx"; id: string }) {
  const router = useRouter(), { me } = useMe();
  if (!can(me, "analyst")) return null;
  return (
    <Action className="btn-main" run={async () => { const r = await api.post<{ id: string }>("/reports", { kind, subject: id }); router.push(`/reports/${r.id}`); }}>Створити звіт</Action>
  );
}
