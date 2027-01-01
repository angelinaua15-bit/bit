"use client";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, ApiError, useApi } from "@/lib/api";
import { Entry } from "@/components/entry";
import { Field, Failure, Form } from "@/components/ui";

export default function Login() {
  const router = useRouter(), state = useApi<{ needs_setup: boolean }>("/auth/state"), [totp, setTotp] = useState(false);
  useEffect(() => { if (state.data?.needs_setup) router.replace("/setup"); }, [state.data, router]);
  return (
    <Entry title="Вхід">
      {state.error && <div className="mb-4"><Failure error={state.error} retry={() => void state.mutate()} /></div>}
      <Form label="Увійти" submit={async (f) => {
        try { await api.post("/auth/login", { email: f.get("email"), password: f.get("password"), code: f.get("code") || null }); } catch (e) { if ((e as ApiError).code === "totp_required") setTotp(true); throw e; }
        const next = new URLSearchParams(location.search).get("next");
        // Лише внутрішні шляхи: посилання на чужий сайт ігнорується.
        location.href = next && /^\/(?![/\\])/.test(next) ? next : "/";
      }}>
        <Field label="Електронна пошта"><input className="field" name="email" type="email" autoComplete="username" required autoFocus /></Field>
        <Field label="Пароль"><input className="field" name="password" type="password" autoComplete="current-password" required /></Field>
        {totp && <Field label="Код з автентифікатора"><input className="field hash" name="code" inputMode="numeric" autoComplete="one-time-code" maxLength={7} required autoFocus /></Field>}
      </Form>
    </Entry>
  );
}
