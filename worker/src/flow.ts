export const LATER_SALE_TEXT =
  "Bu pozisyondan satış yapmışsın, önce satışı iptal etmen gerekir.";

export const EXPIRED_TEXT = "⏳ Cevap verilmedi, almadın sayıldı, takipte";

const LATE_MS = 7 * 24 * 60 * 60 * 1000;
const UNDO_MS = 24 * 60 * 60 * 1000;

export type ParsedCallback =
  | { kind: "decision"; signalId: number; code: "b" | "f" | "s" | "u" | "y" | "l" }
  | { kind: "confirm"; signalId: number; yes: boolean };

export function parseCallback(data: string): ParsedCallback | null {
  const decision = /^d:(\d+):([bfsuyl])$/.exec(data);
  if (decision) {
    return {
      kind: "decision",
      signalId: Number(decision[1]),
      code: decision[2] as "b" | "f" | "s" | "u" | "y" | "l",
    };
  }
  const confirm = /^c:(\d+):([yn])$/.exec(data);
  if (confirm) {
    return { kind: "confirm", signalId: Number(confirm[1]), yes: confirm[2] === "y" };
  }
  return null;
}

export function parseQtyPrice(
  text: string,
  assetType: string,
): { quantity: string; price: string } | { error: string } {
  const parts = text.trim().split(/\s+/);
  if (parts.length !== 2) {
    return { error: "Kaç adet ve hangi fiyattan aldın? Örnek: 50 46,10" };
  }
  const quantity = parseDecimal(parts[0]);
  const price = parseDecimal(parts[1]);
  if (!quantity || !price || Number(price) <= 0 || Number(quantity) <= 0) {
    return { error: "Adet ve fiyatı anlayamadım. Örnek: 50 46,10" };
  }
  if (assetType === "stock" && !isWhole(quantity)) {
    return { error: "Hisse adedi tam sayı olmalı." };
  }
  return { quantity, price };
}

export function needsPriceConfirm(price: string, signalPrice: string): boolean {
  const signal = Number(signalPrice);
  if (!(signal > 0)) return false;
  return Math.abs(Number(price) / signal - 1) > 0.2;
}

export function withinLate(decidedAt: string | null, now: Date): boolean {
  if (!decidedAt) return false;
  const start = new Date(decidedAt).getTime();
  return now.getTime() < start + LATE_MS;
}

export function withinUndo(decidedAt: string | null, now: Date): boolean {
  if (!decidedAt) return false;
  const start = new Date(decidedAt).getTime();
  return now.getTime() < start + UNDO_MS;
}

export function cashIsShort(cash: string | null, quantity: string, price: string): boolean {
  if (cash === null) return false;
  return Number(quantity) * Number(price) > Number(cash);
}

export function decisionKeyboard(signalId: number) {
  return {
    inline_keyboard: [[
      { text: "✅ Aldım", callback_data: `d:${signalId}:b` },
      { text: "✏️ Farklı aldım", callback_data: `d:${signalId}:f` },
      { text: "❌ Almadım", callback_data: `d:${signalId}:s` },
    ]],
  };
}

export function confirmKeyboard(signalId: number, yesLabel: string) {
  return {
    inline_keyboard: [[
      { text: yesLabel, callback_data: `c:${signalId}:y` },
      { text: "İptal", callback_data: `c:${signalId}:n` },
    ]],
  };
}

export function forceKeyboard(signalId: number) {
  return {
    inline_keyboard: [[
      { text: "Yine de kaydet", callback_data: `d:${signalId}:y` },
      { text: "İptal", callback_data: `c:${signalId}:n` },
    ]],
  };
}

export function undoKeyboard(signalId: number) {
  return {
    inline_keyboard: [[
      { text: "↩️ Kararı değiştir", callback_data: `d:${signalId}:u` },
    ]],
  };
}

export function formatTry(value: string): string {
  const negative = value.startsWith("-");
  const raw = negative ? value.slice(1) : value;
  const [whole, fraction = ""] = raw.split(".");
  const cents = fraction.replace(/0+$/, "").slice(0, 2);
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
  const body = cents
    ? `${grouped},${cents.length === 1 ? `${cents}0` : cents}`
    : grouped;
  return `${negative ? "-" : ""}${body} TL`;
}

export function formatQuantity(assetType: string, symbol: string, quantity: string): string {
  const shown = trimNumber(quantity);
  if (assetType === "stock") return `${shown} lot`;
  if (assetType === "commodity") return `${shown} gram`;
  return `${shown} ${symbol.split("/")[0]}`;
}

export function boughtText(
  assetType: string,
  symbol: string,
  quantity: string,
  price: string,
): string {
  return `✅ Aldın: ${formatQuantity(assetType, symbol, quantity)} × ${formatTry(price)}`;
}

function parseDecimal(token: string): string | null {
  const normalized = token.replace(",", ".");
  if (!/^\d+(\.\d+)?$/.test(normalized)) return null;
  return normalized;
}

function isWhole(value: string): boolean {
  const fraction = value.split(".")[1] ?? "";
  return /^0*$/.test(fraction);
}

function trimNumber(value: string): string {
  const [whole, fraction = ""] = value.split(".");
  const rest = fraction.replace(/0+$/, "");
  return rest ? `${whole},${rest}` : whole;
}
