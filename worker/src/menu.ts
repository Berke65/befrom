import { formatQuantity, lineTotal } from "./flow";

export const MENU_KEYBOARD = {
  keyboard: [
    [{ text: "📊 Portföyüm" }, { text: "👻 Kaçırdıklarım" }],
    [{ text: "📈 Karne" }, { text: "➕ İşlem ekle" }],
  ],
  resize_keyboard: true,
  is_persistent: true,
};

const MENU_COMMANDS = new Set<string>([
  "📊 Portföyüm",
  "👻 Kaçırdıklarım",
  "📈 Karne",
  "➕ İşlem ekle",
]);

export function isMenuCommand(text: string): boolean {
  return MENU_COMMANDS.has(text);
}

export interface PositionRow {
  assetId: number;
  symbol: string;
  assetType: string;
  quantity: string;
  marketValue: string | null;
  unrealizedPnl: string | null;
  unrealizedPnlPct: string | null;
}

export interface MissedRow {
  signalId: number;
  symbol: string;
  assetType: string;
  signalDate: string;
  missedPnl: string | null;
  missedPnlPct: string | null;
  hitStop: boolean;
}

export function displayName(symbol: string, assetType: string): string {
  if (assetType === "commodity" || symbol === "XAG_GRAM") return "Gümüş";
  if (assetType === "crypto") return symbol.split("/")[0];
  return symbol.replace(/\.IS$/, "");
}

export function formatMoney(value: string): string {
  const negative = value.trim().startsWith("-");
  const centsTotal = Math.round(Math.abs(Number(value)) * 100);
  const whole = Math.floor(centsTotal / 100);
  const cents = centsTotal % 100;
  const grouped = String(whole).replace(/\B(?=(\d{3})+(?!\d))/g, ".");
  const body = cents === 0 ? grouped : `${grouped},${String(cents).padStart(2, "0")}`;
  return `${negative ? "-" : ""}${body} TL`;
}

export function formatSignedMoney(value: string): string {
  if (value.trim().startsWith("-")) return formatMoney(value);
  if (Number(value) === 0) return formatMoney(value);
  return `+${formatMoney(value)}`;
}

export function formatPct(value: string): string {
  const negative = value.trim().startsWith("-");
  const centsTotal = Math.round(Math.abs(Number(value)) * 100);
  const whole = Math.floor(centsTotal / 100);
  const cents = centsTotal % 100;
  const grouped = String(whole).replace(/\B(?=(\d{3})+(?!\d))/g, ".");
  const frac = cents === 0 ? "" : String(cents).padStart(2, "0").replace(/0$/, "");
  const body = frac ? `${grouped},${frac}` : grouped;
  return `${negative ? "-" : ""}%${body}`;
}

export function formatDay(isoDate: string): string {
  const [year, month, day] = isoDate.slice(0, 10).split("-");
  return `${day}.${month}.${year}`;
}

export function shortDay(isoDate: string): string {
  const [, month, day] = isoDate.slice(0, 10).split("-");
  return `${day}.${month}`;
}

export function portfolioText(rows: PositionRow[], cash: string | null): string {
  if (rows.length === 0 && cash === null) return "Portföy boş.";
  const lines = ["📊 Portföy"];
  let total = 0;
  let pnl = 0;
  let priced = false;
  for (const row of rows) {
    lines.push("", displayName(row.symbol, row.assetType));
    lines.push(formatQuantity(row.assetType, row.symbol, row.quantity));
    if (row.marketValue === null || row.unrealizedPnl === null) {
      lines.push("Son fiyat yok");
      continue;
    }
    priced = true;
    total += Number(row.marketValue);
    pnl += Number(row.unrealizedPnl);
    const pct = row.unrealizedPnlPct === null ? "" : ` (${formatPct(row.unrealizedPnlPct)})`;
    lines.push(`Değer ${formatMoney(row.marketValue)} · ${formatSignedMoney(row.unrealizedPnl)}${pct}`);
  }
  lines.push("");
  if (cash !== null) total += Number(cash);
  if (priced || cash !== null) lines.push(`Toplam değer: ${formatMoney(String(total))}`);
  if (priced) lines.push(`Kâr/Zarar: ${formatSignedMoney(String(pnl))}`);
  lines.push(cash === null ? "Nakit girilmedi" : `Nakit: ${formatMoney(cash)}`);
  return lines.join("\n");
}

export function sellKeyboard(rows: PositionRow[]) {
  return {
    inline_keyboard: rows.map((row) => [{
      text: `Sat ${displayName(row.symbol, row.assetType)}`,
      callback_data: `s:${row.assetId}`,
    }]),
  };
}

export function missedLine(row: MissedRow): string {
  const name = displayName(row.symbol, row.assetType);
  const when = shortDay(row.signalDate);
  if (row.missedPnl === null || row.missedPnlPct === null) {
    return `#${row.signalId} ${name} (${when}) → son fiyat yok`;
  }
  const mark = row.hitStop ? "🔴 stop olurdu" : Number(row.missedPnl) < 0 ? "🔴" : "🟢";
  return `#${row.signalId} ${name} (${when}) → alsaydın şu an ${formatSignedMoney(row.missedPnl)} (${formatPct(row.missedPnlPct)}) ${mark}`;
}

export function missedText(rows: MissedRow[], totalCount: number, totalPnl: string | null): string {
  if (totalCount === 0) return "Kaçırılan sinyal yok.";
  const lines = ["👻 Kaçırdıklarım", ...rows.map(missedLine)];
  if (totalCount > rows.length) lines.push(`Son ${rows.length} tanesi gösteriliyor.`);
  lines.push(`Toplam: ${totalPnl === null ? "fiyat yok" : formatSignedMoney(totalPnl)}`);
  return lines.join("\n");
}

export function detailKeyboard(rows: MissedRow[]) {
  const buttons = rows.map((row) => ({
    text: `Detay #${row.signalId}`,
    callback_data: `k:${row.signalId}`,
  }));
  const inline_keyboard: { text: string; callback_data: string }[][] = [];
  for (let index = 0; index < buttons.length; index += 2) {
    inline_keyboard.push(buttons.slice(index, index + 2));
  }
  return { inline_keyboard };
}

export function detailText(row: {
  signalId: number;
  symbol: string;
  assetType: string;
  entryPrice: string | null;
  lastClose: string | null;
  maxClose: string | null;
  minClose: string | null;
  hitStop: boolean;
}): string {
  const price = (value: string | null) => (value === null ? "yok" : formatMoney(value));
  return [
    `#${row.signalId} ${displayName(row.symbol, row.assetType)}`,
    `Giriş: ${price(row.entryPrice)}`,
    `Bugün: ${price(row.lastClose)}`,
    `En yüksek: ${price(row.maxClose)}`,
    `En düşük: ${price(row.minClose)}`,
    `Stop: ${row.hitStop ? "olurdu" : "olmadı"}`,
  ].join("\n");
}

export function reportText(total: number, bought: number, skipped: number, unanswered: number): string {
  return [
    "Haftalık karne Faz 2B'de geliyor",
    `Sinyal: ${total}`,
    `Aldın: ${bought}`,
    `Almadın: ${skipped}`,
    `Cevapsız: ${unanswered}`,
  ].join("\n");
}

export function kindKeyboard() {
  return {
    inline_keyboard: [
      [
        { text: "Alış", callback_data: "m:buy" },
        { text: "Satış", callback_data: "m:sell" },
      ],
      [
        { text: "Nakit ekle", callback_data: "m:in" },
        { text: "Nakit çek", callback_data: "m:out" },
      ],
    ],
  };
}

export function todayKeyboard() {
  return { inline_keyboard: [[{ text: "Bugün", callback_data: "t:today" }]] };
}

export function tradeConfirmKeyboard() {
  return {
    inline_keyboard: [[
      { text: "Onayla", callback_data: "c:0:y" },
      { text: "İptal", callback_data: "c:0:n" },
    ]],
  };
}

export function manualForceKeyboard() {
  return {
    inline_keyboard: [[
      { text: "Yine de kaydet", callback_data: "m:y" },
      { text: "İptal", callback_data: "c:0:n" },
    ]],
  };
}

export function tradeSummary(input: {
  kind: "buy" | "sell" | "deposit" | "withdraw";
  assetType?: string;
  symbol?: string;
  quantity: string;
  price?: string;
  txDate: string;
}): string {
  const when = formatDay(input.txDate);
  if (input.kind === "deposit") return `${formatMoney(input.quantity)} nakit girişi, ${when}. Kaydedeyim mi?`;
  if (input.kind === "withdraw") return `${formatMoney(input.quantity)} nakit çıkışı, ${when}. Kaydedeyim mi?`;
  const verb = input.kind === "sell" ? "satış" : "alış";
  const amount = formatQuantity(input.assetType ?? "", input.symbol ?? "", input.quantity);
  const name = input.assetType === "crypto" ? "" : ` ${displayName(input.symbol ?? "", input.assetType ?? "")}`;
  const price = input.price ?? "0";
  const total = formatMoney(lineTotal(input.quantity, price));
  return `${amount}${name} × ${formatMoney(price)} = ${total} ${verb}, ${when}. Kaydedeyim mi?`;
}

export function tradeSaved(input: {
  kind: "buy" | "sell" | "deposit" | "withdraw";
  assetType?: string;
  symbol?: string;
  quantity: string;
  price?: string;
  txDate: string;
}): string {
  return `Kaydettim. ${tradeSummary(input).replace(/ Kaydedeyim mi\?$/, ".")}`;
}

export function normalizeSymbol(text: string): string {
  return text.trim().toLocaleLowerCase("tr")
    .replaceAll("ı", "i")
    .replaceAll("ğ", "g")
    .replaceAll("ü", "u")
    .replaceAll("ş", "s")
    .replaceAll("ö", "o")
    .replaceAll("ç", "c")
    .replace(/\s+/g, "");
}
