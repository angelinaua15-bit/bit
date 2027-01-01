import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import "@fontsource-variable/onest";
import "@fontsource-variable/unbounded";
import "@fontsource-variable/jetbrains-mono";
import "./globals.css";
import { Shell } from "@/components/shell";

export const metadata: Metadata = { title: "LOST BITCOIN RESEARCH", description: "Дослідження блокчейну Bitcoin та відновлення активів для підтверджених власників", robots: { index: false } };
export const viewport: Viewport = { themeColor: "#0a0726" };

export default function Layout({ children }: { children: ReactNode }) {
  return <html lang="uk"><body><Shell>{children}</Shell></body></html>;
}
