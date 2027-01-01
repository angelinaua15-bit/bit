import Link from "next/link";
export default function NotFound() {
  return <div><h1>Такої сторінки немає</h1><p className="mt-3 text-soft">Перевірте адресу або поверніться до огляду.</p><Link className="btn-main mt-5" href="/">До огляду</Link></div>;
}
