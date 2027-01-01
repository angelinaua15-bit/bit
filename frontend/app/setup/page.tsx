"use client";
import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { api, useApi } from "@/lib/api";
import { Entry } from "@/components/entry";
import { Field, Form } from "@/components/ui";

export default function Setup() {
  const router = useRouter(), { data } = useApi<{ needs_setup: boolean }>("/auth/state");
  useEffect(() => { if (data && !data.needs_setup) router.replace("/login"); }, [data, router]);
  return (
    <Entry title="Створення адміністратора">
      <Form label="Створити й увійти" submit={async (f) => {
        if (f.get("password") !== f.get("repeat")) throw new Error("Паролі не збігаються");
        await api.post("/auth/setup", { setup_token: f.get("setup_token"), name: f.get("name"), email: f.get("email"), password: f.get("password") });
        location.href = "/";
      }}>
        <Field label="Код запуску" hint="Значення SETUP_TOKEN з файлу .env. Скрипт запуску також показує його в терміналі."><input className="field hash" name="setup_token" autoComplete="off" required autoFocus /></Field>
        <Field label="Ім'я"><input className="field" name="name" autoComplete="name" required /></Field>
        <Field label="Електронна пошта"><input className="field" name="email" type="email" autoComplete="username" required /></Field>
        <Field label="Пароль" hint="Щонайменше 12 символів"><input className="field" name="password" type="password" autoComplete="new-password" minLength={12} required /></Field>
        <Field label="Пароль ще раз"><input className="field" name="repeat" type="password" autoComplete="new-password" minLength={12} required /></Field>
      </Form>
    </Entry>
  );
}
