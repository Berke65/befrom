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
  | { kind: "today" }
  | { kind: "hold"; alertId: number };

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
  const hold = /^h:(\d+)$/.exec(data);
  if (hold) return { kind: "hold", alertId: Number(hold[1]) };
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
  const quantityRead = parseNumber(parts[0], "qty");
  const priceRead = parseNumber(parts[1], "qty");
  if (!quantityRead || !priceRead) {
    return { error: `Adet ve fiyatı anlayamadım. Örnek: 50 46,10` };
  }
  if ("ambiguous" in quantityRead) return { error: ambiguityText(quantityRead.ambiguous) };
  if ("ambiguous" in priceRead) return { error: ambiguityText(priceRead.ambiguous) };
  const quantity = quantityRead.value;
  const price = priceRead.value;
  if (Number(price) <= 0 || Number(quantity) <= 0) {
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
  const read = parseNumber(text.trim(), "cash");
  if (!read) return { error: "Tutarı anlayamadım. Örnek: 5000" };
  if ("ambiguous" in read) return { error: ambiguityText(read.ambiguous) };
  if (Number(read.value) <= 0) return { error: "Tutarı anlayamadım. Örnek: 5000" };
  return { amount: read.value };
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

export type NumberMode = "cash" | "qty";

export type NumberRead =
  | { value: string }
  | { ambiguous: { whole: string; decimal: string } }
  | null;

const GROUPED = /^[1-9]\d{0,2}(\.\d{3})+$/;

/**
 * Türkçe sayı okuma.
 * - Nokta ve virgül birlikte: nokta binlik, virgül ondalık (13.000,50 → 13000.50).
 * - Sadece virgül: ondalık (103,80 → 103.80). Nakitte noktasız ve virgülden sonra
 *   tam 3 rakam (13,000) belirsizdir, sorulur.
 * - Birden fazla nokta: binlik (1.000.000 → 1000000).
 * - Tek nokta: nakitte sonrasında tam 3 rakam binlik, değilse ondalık. Adet/fiyatta
 *   "0." ile başlıyorsa ondalık, tam 3 rakamsa belirsiz (sorulur), değilse ondalık.
 */
export function parseNumber(token: string, mode: NumberMode): NumberRead {
  const text = token.trim();
  if (!/^[\d.,]+$/.test(text)) return null;
  const commas = text.split(",").length - 1;
  const dots = text.split(".").length - 1;
  if (commas > 1) return null;

  if (commas === 1 && dots > 0) {
    const [whole, fraction] = text.split(",");
    if (!GROUPED.test(whole) || !/^\d+$/.test(fraction)) return null;
    return { value: `${whole.replaceAll(".", "")}.${fraction}` };
  }
  if (commas === 1) {
    const [whole, fraction] = text.split(",");
    if (!/^\d+$/.test(whole) || !/^\d+$/.test(fraction)) return null;
    if (mode === "cash" && fraction.length === 3 && !/^0+$/.test(whole)) {
      return { ambiguous: readings(whole, fraction) };
    }
    return { value: `${whole}.${fraction}` };
  }
  if (dots > 1) {
    if (!GROUPED.test(text)) return null;
    return { value: text.replaceAll(".", "") };
  }
  if (dots === 1) {
    const [whole, fraction] = text.split(".");
    if (!/^\d+$/.test(whole) || !/^\d+$/.test(fraction)) return null;
    const thousands = fraction.length === 3 && GROUPED.test(text);
    if (mode === "cash") {
      return { value: thousands ? `${whole}${fraction}` : `${whole}.${fraction}` };
    }
    if (thousands) return { ambiguous: readings(whole, fraction) };
    return { value: `${whole}.${fraction}` };
  }
  return { value: text };
}

export function ambiguityText(read: { whole: string; decimal: string }): string {
  const { whole, decimal } = read;
  const ask = `Bunu iki türlü okuyabilirim. ${whole} ${questionWord(whole)}, ${decimal} ${questionWord(decimal)}?`;
  if (decimal.includes(",")) {
    return `${ask} Lütfen noktasız (${whole}) ya da virgülle (${decimal}) yaz.`;
  }
  return `${ask} Lütfen ${whole} ya da ${decimal} olarak yaz.`;
}

/** Adet × fiyat, kuruşa yuvarlanmış (yarım yukarı), ondalık nokta ile. */
export function lineTotal(quantity: string, price: string): string {
  const product = scaled(quantity) * scaled(price);
  const unit = 100000000n * 1000000n;
  const negative = product < 0n;
  const absolute = negative ? -product : product;
  const cents = (absolute + unit / 2n) / unit;
  const whole = cents / 100n;
  const rest = String(cents % 100n).padStart(2, "0");
  return `${negative ? "-" : ""}${whole}.${rest}`;
}

function readings(whole: string, fraction: string): { whole: string; decimal: string } {
  const joined = `${whole}${fraction}`.replace(/^0+(?=\d)/, "");
  const kept = fraction.replace(/0+$/, "");
  return { whole: joined, decimal: kept ? `${whole},${kept}` : whole };
}

const UNIT_WORD = ["mı", "mi", "mi", "mü", "mü", "mi", "mı", "mi", "mi", "mu"];
const TEN_WORD = ["", "mu", "mi", "mu", "mı", "mi", "mı", "mi", "mi", "mı"];
const GROUP_WORD = ["", "mi", "mu", "mı"];

/** Sayının sesli okunuşundaki son kelimeye göre soru eki: 13 → mü, 1250 → mi. */
function questionWord(shown: string): string {
  const [whole, fraction] = shown.split(",");
  const digits = (fraction ?? whole).replace(/^0+(?=\d)/, "");
  if (/^0+$/.test(digits)) return UNIT_WORD[0];
  let rest = digits;
  for (let group = 0; rest.length > 0; group += 1) {
    const chunk = rest.slice(-3).padStart(3, "0");
    rest = rest.slice(0, -3);
    if (chunk === "000") continue;
    if (group > 0) return GROUP_WORD[Math.min(group, 3)];
    if (chunk[2] !== "0") return UNIT_WORD[Number(chunk[2])];
    if (chunk[1] !== "0") return TEN_WORD[Number(chunk[1])];
    return "mü";
  }
  return UNIT_WORD[0];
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
