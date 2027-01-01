import type { Tone } from "./ui";
export const TX_STATUS: Record<"draft" | "approved" | "signed" | "broadcast" | "confirmed" | "rejected", [Tone, string]> = {
  draft: ["warn", "чекає затвердження"], approved: ["info", "чекає підпису"], signed: ["info", "підписано"], broadcast: ["info", "надіслано в мережу"], confirmed: ["good", "підтверджено"], rejected: ["mute", "скасовано"],
};
