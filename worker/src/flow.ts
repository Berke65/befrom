export const LATER_SALE_TEXT =
  "Bu pozisyondan satış yapmışsın, önce satışı iptal etmen gerekir.";

export const OVERSELL_TEXT = "Eldeki miktardan fazla satılamaz.";

export const EXPIRED_TEXT = "⏳ Cevap verilmedi, almadın sayıldı, takipte";

const LATE_MS = 7 * 24 * 60 * 60 * 1000;
const UNDO_MS = 24 * 60 * 60 * 1000;

export type ParsedCallback =
  | { kind: "decision"; signalId: number; code: "b" | "f" | "s" | "u" | "y" | "l" }
  | { kind: "confirm"; signalId: number; yes: boolean }
  | { kind: "sell"; assetId: number }
  | { kind: "detail"; signalId: number }
  | { kind: "manual"; code: "buy" | "sell" | "in" | "out" | "y" }
  | { kind: "today" };

export function parseCallback(data: string): ParsedCallback | null {
  const sell = /^s:(\d+)$/.exec(data);
  if (sell) return { kind: "sell", assetId: Number(sell[1]) };
  const detail = /^k:(\d+)$/.exec(data);
  if (detail) return { kind: "detail", signalId: Number(detail[1]) };
  const manual = /^m:(buy|sell|in|out|y)$/.exec(data);
  if (manual) {
    return { kind: "manual", code: manual[1] as "buy" | "sell" | "in" | "out" | "y" };
  }
  if (data === "t:today") return { kind: "today" };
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
  verb: "aldın" | "sattın" = "aldın",
): { quantity: string; price: string } | { error: string } {
  const parts = text.trim().split(/\s+/);
  if (parts.length !== 2) {
    return { error: `Kaç adet ve hangi fiyattan ${verb}? Örnek: 50 46,10` };
  }
  const quantity = parseDecimal(parts[0]);
  const price = parseDecimal(parts[1]);
  if (!quantity || !price || Number(price) <= 0 || Number(quantity) <= 0) {
    return { error: `Adet ve fiyatı anlayamadım. Örnek: 50 46,10` };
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

export function parseAmount(text: string): { amount: string } | { error: string } {
  const amount = parseDecimal(text.trim());
  if (!amount || Number(amount) <= 0) return { error: "Tutarı anlayamadım. Örnek: 5000" };
  return { amount };
}

export function exceeds(quantity: string, held: string): boolean {
  return scaled(quantity) > scaled(held);
}

export function parseDate(text: string): string | { error: string } {
  const trimmed = text.trim();
  const word = trimmed.toLocaleLowerCase("tr");
  if (word === "bugün" || word === "bugun") return "today";
  const dotted = /^(\d{1,2})\.(\d{1,2})\.(\d{4})$/.exec(trimmed);
  if (dotted) return calendarDate(dotted[3], dotted[2], dotted[1]);
  const iso = /^(\d{4})-(\d{2})-(\d{2})$/.exec(trimmed);
  if (iso) return calendarDate(iso[1], iso[2], iso[3]);
  return { error: "Tarihi anlayamadım. Örnek: 03.12.2026" };
}

export function istanbulDate(now: Date): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Europe/Istanbul",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(now);
}

function calendarDate(year: string, month: string, day: string): string | { error: string } {
  const y = Number(year);
  const m = Number(month);
  const d = Number(day);
  const date = new Date(Date.UTC(y, m - 1, d));
  if (date.getUTCFullYear() !== y || date.getUTCMonth() !== m - 1 || date.getUTCDate() !== d) {
    return { error: "Tarihi anlayamadım. Örnek: 03.12.2026" };
  }
  return `${year.padStart(4, "0")}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
}

function scaled(value: string): bigint {
  const negative = value.startsWith("-");
  const raw = negative ? value.slice(1) : value;
  const [whole, frac = ""] = raw.split(".");
  const amount = BigInt(whole || "0") * 100000000n + BigInt((frac + "00000000").slice(0, 8));
  return negative ? -amount : amount;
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
