"use client";
import useSWR, { type SWRConfiguration } from "swr";

export class ApiError extends Error {
  constructor(message: string, public status: number, public code: string) {
    super(message);
  }
}

async function request(method: string, path: string, body?: unknown): Promise<Response> {
  const form = body instanceof FormData;
  let res: Response;
  try {
    res = await fetch(`/api/v1${path}`, {
      method,
      credentials: "same-origin",
      headers: body && !form ? { "Content-Type": "application/json" } : undefined,
      body: body === undefined ? undefined : form ? body : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("Немає з'єднання із сервером", 0, "network");
  }
  if (!res.ok) {
    const err = await res.json().then((d) => d.error).catch(() => null);
    throw new ApiError(err?.message ?? `Сервер відповів кодом ${res.status}`, res.status, err?.code ?? "unknown");
  }
  return res;
}

export const api = {
  get: <T,>(p: string): Promise<T> => request("GET", p).then((r) => r.json()),
  post: <T,>(p: string, b?: unknown): Promise<T> => request("POST", p, b).then((r) => r.json()),
  put: <T,>(p: string, b: unknown): Promise<T> => request("PUT", p, b).then((r) => r.json()),
  patch: <T,>(p: string, b: unknown): Promise<T> => request("PATCH", p, b).then((r) => r.json()),
  del: <T,>(p: string): Promise<T> => request("DELETE", p).then((r) => r.json()),
  /** Завантажує файл через fetch, щоб показати помилку сервера, а не зберегти її як файл. */
  async download(method: "GET" | "POST", path: string, name: string, body?: unknown) {
    const blob = await (await request(method, path, body)).blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 30_000);
  },
};

export function useApi<T>(path: string | null, opts?: SWRConfiguration<T, ApiError>) {
  return useSWR<T, ApiError>(path, api.get, { revalidateOnFocus: false, shouldRetryOnError: false, ...opts });
}

export type Role = "admin" | "analyst" | "auditor";
export interface Me { id: string; email: string; name: string; role: Role; totp_enabled: boolean; is_active: boolean; last_login_at: string | null; created_at: string }
export interface Check { ok: boolean | null; error?: string; ms?: number; height?: number; version?: string; host?: string; peers?: number; progress?: number; synced?: boolean; txindex?: boolean; blockfilter?: boolean; pruned?: boolean; provider?: string; model?: string; seen_seconds_ago?: number }
export interface Status { network: string; mode: string; postgres: Check; redis: Check; worker: Check; core: Check; esplora: Check; ai: Check; broadcast_enabled: boolean; second_approver: boolean; max_upload_mb: number }
export interface Fact { text: string; ref: string | null }
export interface Assumption { text: string; confidence: "low" | "medium" | "high"; basis: string }
export interface Block { hash: string; height: number; time: number; tx_count: number; size: number; weight: number; previous: string | null; next: string | null; difficulty: number; merkle_root: string; nonce: number; bits: string; version: number; source: string }
export interface Overview { source: string; height: number; difficulty: number; blocks: Block[]; mempool: { count: number; vsize: number; total_fee: number }; fees: { fast: number | null; medium: number | null; slow: number | null; minimum: number | null }; at: number }
export interface Out { value: number; type: string; type_name?: string; address: string | null; script: string }
export interface Tx { txid: string; version: number; locktime: number; size: number; weight: number; fee: number | null; source: string; vin: { coinbase: boolean; txid: string | null; vout: number | null; sequence: number; prevout: Out | null }[]; vout: Out[]; status: { confirmed: boolean; height: number | null; block_hash: string | null; time: number | null } }
export interface Entry { txid: string; time: number | null; height: number | null; confirmed: boolean; received: number; spent: number; delta: number; direction: "in" | "out"; coinbase: boolean }
export interface AddressInfo { address: string; network: string; type: string; type_name: string; confirmed: number; unconfirmed: number; received: number | null; sent: number | null; tx_count: number | null; utxo_count: number; source: string; host?: string; height: number; scanned_at?: string }
export interface AddressAnalysis { facts: Fact[]; assumptions: Assumption[]; stats: { first_seen: Entry | null; last_seen: Entry | null; last_spent: Entry | null; idle_seconds: number | null; pubkey_exposed: boolean; incoming: number; outgoing: number }; series: { time: number; height: number; balance: number }[]; months: { month: string; received: number; spent: number; count: number }[]; counterparties: { address: string; in: number; out: number; txs: number }[]; cluster: { address: string; shared_txs: number }[]; complete: boolean; loaded: number; total: number; source: string }
export interface Finding { text: string; level: "info" | "warning" | "serious" | "critical" }
export interface Wallet { format: string; name: string; encrypted: boolean | null; encryption: { cipher: string; kdf: string; iterations: number | null } | null; created: number | null; network: string | null; addresses: { address: string; label: string | null; role: string }[]; address_count: number; records: Record<string, number>; details: Record<string, unknown>; findings: Finding[]; warnings: Finding[]; recovery: string[]; integrity: "ok" | "damaged" }
export interface Evidence { id: string; case_id: string | null; name: string; size: number; sha256: string; expected_sha256: string | null; origin: string; origin_path: string | null; origin_mtime: string | null; status: "pending" | "analyzed" | "failed"; kind: string | null; is_wallet: boolean; error: string | null; verified_at: string | null; verified_ok: boolean | null; created_at: string; title: string | null; case_number?: string; case_title?: string; analysis?: { type: string; title: string; entropy: number; metadata: Record<string, unknown>; findings: Finding[]; hashes: Record<string, string>; wallet: Wallet | null; analyzed_at: string } | null }
export interface Case { id: string; number: string; title: string; description: string | null; client_id: string | null; client_name?: string | null; status: "open" | "closed"; read_only: boolean; created_at: string; evidence_count?: number }
export interface Asset { id: string; label: string; address: string; network: string; type: string; type_name: string; client_id: string | null; client_name?: string | null; case_id: string | null; notes: string | null; monitor: boolean; ownership: "verified" | "unverified"; ownership_at: string | null; archived: boolean; balance: { confirmed: number; unconfirmed: number; utxo_count: number; at: string; height: number; source: string } | null; created_at: string }
export interface Draft { id: string; asset_id: string; asset_label: string; source: string; status: "draft" | "approved" | "signed" | "broadcast" | "confirmed" | "rejected"; destination: string; amount: number; fee: number; fee_rate: number; vsize: number; change: number; purpose: string; txid: string | null; block_height: number | null; approved_at: string | null; signed_at: string | null; broadcast_at: string | null; reject_reason: string | null; created_at: string; inputs?: { txid: string; vout: number; value: number }[]; psbt?: string | null; created_by_name?: string; approved_by_name?: string; broadcast_by_name?: string; info?: { locktime: number; unsigned_txid: string } }
