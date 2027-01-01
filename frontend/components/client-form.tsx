import { Field } from "./ui";

interface Values { name?: string; email?: string | null; reference?: string | null; notes?: string | null }

export function ClientFields({ v = {} }: { v?: Values }) {
  return (
    <>
      <Field label="Ім'я або назва"><input name="name" className="field" defaultValue={v.name} required maxLength={200} /></Field>
      <Field label="Електронна пошта"><input name="email" type="email" className="field" defaultValue={v.email ?? ""} /></Field>
      <Field label="Номер договору"><input name="reference" className="field" defaultValue={v.reference ?? ""} maxLength={100} /></Field>
      <Field label="Примітки"><textarea name="notes" className="field min-h-20" defaultValue={v.notes ?? ""} /></Field>
    </>
  );
}
ClientFields.read = (f: FormData) => ({ name: f.get("name"), email: f.get("email") || null, reference: f.get("reference") || null, notes: f.get("notes") || null });
