import { closeLag, STALE_LAG, usesCalendarDays } from "./calendar";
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
  /**
   * v_positions.last_close / last_close_date: price_history'deki en yeni mum,
   * gerçek (güncel) ölçek. Maliyet gerçek işlemlerden gelir; öneri ölçeği
   * yalnız sinyal rakamları içindir, burada uygulanmaz.
   */
  lastClose?: string | null;
  lastCloseDate?: string | null;
}

/** Kaçırılan sinyal: tek ölçüm tanımıyla, Python'un yazdığı gölge alanları. */
export interface MissedRow {
  signalId: number;
  symbol: string;
  assetType: string;
  signalDate: string;
  decisionStatus: string;
  shadowStatus: string | null;
  exitReason: string | null;
  exitDate: string | null;
  netPnl: string | null;
  netPct: string | null;
  stopDistancePct: string | null;
  /** Aynı varlıkta önceki kaçırılan öneri hâlâ takipteyken geldi. */
  isRepeat?: boolean;
}

/**
 * Kaçırdıklarım toplamları (MISSED_LIST_SQL, bütün kaçırılanlar üzerinden).
 * Tutarlar numeric metni; hiç fiyatlı satır yoksa null.
 */
export interface MissedSummary {
  totalCount: number;
  totalPnl: string | null;
  closedCount: number;
  closedPnl: string | null;
  openCount: number;
  openUnpriced: number;
  openPnl: string | null;
  waitingCount: number;
  repeatCount: number;
  uniquePnl: string | null;
  hiddenCount: number;
  hiddenPnl: string | null;
  entryCount: number;
  entryCost: string | null;
}

export const TELEGRAM_TEXT_LIMIT = 4096;

export interface DetailRow {
  signalId: number;
  symbol: string;
  assetType: string;
  decisionStatus: string;
  signalDate: string;
  signalPrice: string;
  stopPrice: string;
  shadowStatus: string | null;
  entryDate: string | null;
  entryPrice: string | null;
  exitDate: string | null;
  exitReason: string | null;
  markDate: string | null;
  markPrice: string | null;
  maxHigh: string | null;
  minLow: string | null;
  feeRate: string | null;
  netPct: string | null;
  netPnl: string | null;
  benchmarkPct: string | null;
  stopDistancePct: string | null;
  /** Öneri ölçeği çarpanı (güncel / öneri); 1 ya da yoksa not gösterilmez. */
  scaleFactor?: string | null;
  lastRawClose?: string | null;
  lastRawCloseDate?: string | null;
}

export const COMMISSION_NOTE = "komisyon dahil";

const BENCHMARK_LABELS: Record<string, string> = {
  stock: "BIST 100",
  crypto: "BTC",
  commodity: "Dolar",
};

export function decisionLabel(status: string): string {
  if (status === "expired") return "süresi doldu";
  if (status === "skipped") return "almadın";
  if (status === "pending") return "cevapsız";
  return "aldın";
}

function exitLabel(reason: string | null): string {
  if (reason === "stop") return "stop oldu";
  if (reason === "gap") return "stop oldu (boşlukla açılış)";
  return "vade doldu";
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

export const PORTFOLIO_PRICE_NOTE = "Fiyatlar günlük kapanış, anlık değil.";

/** "18.12 kapanışı" ya da bayatsa "15.12 kapanışı ⚠️ 4 işlem günü eski". */
export function closeDateText(assetType: string, closeDate: string, now: Date): string {
  const base = `${shortDay(closeDate)} kapanışı`;
  const lag = closeLag(assetType, closeDate, now);
  if (lag < STALE_LAG) return base;
  const unit = usesCalendarDays(assetType) ? "gün" : "işlem günü";
  return `${base} ⚠️ ${lag} ${unit} eski`;
}

export function portfolioText(rows: PositionRow[], cash: string | null, now: Date): string {
  if (rows.length === 0 && cash === null) return "Portföy boş.";
  const lines = ["📊 Portföy"];
  let total = 0;
  let pnl = 0;
  let priced = false;
  let stale = false;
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
    if (row.lastClose && row.lastCloseDate) {
      const when = closeDateText(row.assetType, row.lastCloseDate, now);
      if (when.includes("⚠️")) stale = true;
      lines.push(`Son kapanış ${formatMoney(row.lastClose)} (${when})`);
    }
    const pct = row.unrealizedPnlPct === null ? "" : ` (${formatPct(row.unrealizedPnlPct)})`;
    lines.push(`Değer ${formatMoney(row.marketValue)} · ${formatSignedMoney(row.unrealizedPnl)}${pct}`);
  }
  lines.push("");
  if (cash !== null) total += Number(cash);
  if (priced || cash !== null) lines.push(`Toplam değer: ${formatMoney(String(total))}`);
  if (priced) lines.push(`Kâr/Zarar: ${formatSignedMoney(String(pnl))}`);
  lines.push(cash === null ? "Nakit girilmedi" : `Nakit: ${formatMoney(cash)}`);
  if (priced) lines.push(PORTFOLIO_PRICE_NOTE);
  if (stale) lines.push("⚠️ Eski fiyatlı pozisyon var; toplam o fiyatla hesaplandı.");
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
  const repeat = row.isRepeat ? ", tekrar" : "";
  const head = `#${row.signalId} ${name} (${shortDay(row.signalDate)}, ${decisionLabel(row.decisionStatus)}${repeat})`;
  if (row.shadowStatus === null || row.shadowStatus === "waiting_entry") {
    return `${head} → giriş bekleniyor`;
  }
  if (row.netPnl === null || row.netPct === null) return `${head} → son fiyat yok`;
  const amount = `${formatSignedMoney(row.netPnl)} (${formatPct(row.netPct)})`;
  if (row.shadowStatus === "closed") {
    const when = row.exitDate === null ? "" : ` ${shortDay(row.exitDate)}`;
    const mark = row.exitReason === "horizon" && Number(row.netPnl) >= 0 ? "🟢" : "🔴";
    return `${head} → ${exitLabel(row.exitReason)}${when}: alsaydın ${amount} ${mark}`;
  }
  const mark = Number(row.netPnl) < 0 ? "🔴" : "🟢";
  const distance = row.stopDistancePct === null ? "" : ` · stopa ${formatPct(row.stopDistancePct)}`;
  return `${head} → alsaydın şu an ${amount} ${mark}${distance}`;
}

function pnlText(value: string | null): string {
  return value === null ? "fiyat yok" : formatSignedMoney(value);
}

/** Tam TL'ye yuvarlanmış tutar ("27.813 TL"); hesap kuruşuyla SQL'de kalır. */
export function formatWholeMoney(value: string): string {
  return formatMoney(String(Math.round(Number(value))));
}

export function missedSummaryLines(summary: MissedSummary, shown: number): string[] {
  const scope = summary.totalCount > shown
    ? `Toplam, ${summary.totalCount} öneri (son ${shown} tanesi listede):`
    : `Toplam, ${summary.totalCount} öneri:`;
  const lines = ["", scope];
  if (summary.closedCount > 0) {
    lines.push(`• Biten ${summary.closedCount}: ${pnlText(summary.closedPnl)}`);
  }
  if (summary.openCount > 0) {
    const unpriced = summary.openUnpriced > 0 ? ` (${summary.openUnpriced} tanesinde fiyat yok)` : "";
    lines.push(`• Süren ${summary.openCount}: ${pnlText(summary.openPnl)}${unpriced}`);
  }
  if (summary.waitingCount > 0) {
    lines.push(`• Girişi bekleyen ${summary.waitingCount}: toplama girmez`);
  }
  if (summary.closedCount + summary.openCount > 0) {
    const unique = summary.repeatCount > 0
      ? ` · tekrarsız: ${pnlText(summary.uniquePnl)} (${summary.repeatCount} tekrar)`
      : "";
    lines.push(`• Hepsi: ${pnlText(summary.totalPnl)}${unique}`);
  }
  if (summary.hiddenCount > 0) {
    lines.push(`• Listede olmayan ${summary.hiddenCount} öneri: ${pnlText(summary.hiddenPnl)}`);
  }
  if (summary.entryCount > 0 && summary.entryCost !== null) {
    lines.push(
      `Hepsini almak ${formatWholeMoney(summary.entryCost)} isterdi (${summary.entryCount} giriş × lot, `
        + `${COMMISSION_NOTE}); tek bütçeyle yapılamayabilir.`,
    );
  }
  lines.push("Giriş sinyalden sonraki mumun açılışı; stop kuralı uygulanır.");
  return lines;
}

export function missedText(rows: MissedRow[], summary: MissedSummary): string {
  if (summary.totalCount === 0) return "Kaçırılan sinyal yok.";
  const head = `👻 Kaçırdıklarım (${COMMISSION_NOTE})`;
  const tail = missedSummaryLines(summary, rows.length);
  const body = rows.map(missedLine);
  let text = [head, ...body, ...tail].join("\n");
  // Telegram sınırı: özet korunur, liste satırları sondan atılır.
  let dropped = 0;
  while (text.length > TELEGRAM_TEXT_LIMIT && body.length > 0) {
    body.pop();
    dropped += 1;
    text = [head, ...body, `… ${dropped} satır kısaltıldı`, ...tail].join("\n");
  }
  return text;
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

function feeText(feeRate: string | null): string {
  if (feeRate === null) return COMMISSION_NOTE;
  return `${COMMISSION_NOTE}, tek yön ${formatPct(String(Number(feeRate) * 100))}`;
}

export function detailText(row: DetailRow): string {
  const lines = [
    `#${row.signalId} ${displayName(row.symbol, row.assetType)} · ${decisionLabel(row.decisionStatus)}`,
    `Önerilen: ${formatMoney(row.signalPrice)} (${shortDay(row.signalDate)} kapanışı)`,
  ];
  if (row.entryPrice === null || row.entryDate === null) {
    lines.push("Giriş: bekleniyor (sinyalden sonraki mumun açılışı)");
    lines.push(`Stop: ${formatMoney(row.stopPrice)}`);
    return lines.join("\n");
  }
  lines.push(`Giriş: ${formatMoney(row.entryPrice)} (${shortDay(row.entryDate)} açılışı)`);
  const closed = row.shadowStatus === "closed";
  if (row.markPrice !== null && row.markDate !== null) {
    lines.push(closed
      ? `Çıkış: ${formatMoney(row.markPrice)} (${exitLabel(row.exitReason)}, ${shortDay(row.markDate)})`
      : `Bugün: ${formatMoney(row.markPrice)} (${shortDay(row.markDate)} kapanışı)`);
  } else {
    lines.push("Bugün: son fiyat yok");
  }
  if (row.maxHigh !== null && row.minLow !== null) {
    lines.push(`En yüksek: ${formatMoney(row.maxHigh)} · En düşük: ${formatMoney(row.minLow)}`);
  }
  if (closed) {
    lines.push(`Stop: ${formatMoney(row.stopPrice)} · ${row.exitReason === "horizon" ? "olmadı" : "oldu"}`);
  } else {
    const distance = row.stopDistancePct === null ? "" : ` · stopa ${formatPct(row.stopDistancePct)}`;
    lines.push(`Stop: ${formatMoney(row.stopPrice)} · olmadı${distance}`);
  }
  if (row.netPnl !== null && row.netPct !== null) {
    lines.push(`Alsaydın: ${formatSignedMoney(row.netPnl)} (${formatPct(row.netPct)}), ${feeText(row.feeRate)}`);
  }
  const label = BENCHMARK_LABELS[row.assetType] ?? "Kıyas";
  lines.push(`Kıyas (${label}, aynı dönem): ${row.benchmarkPct === null ? "yok" : formatPct(row.benchmarkPct)}`);
  const note = scaleNote(row);
  if (note) lines.push(note);
  return lines.join("\n");
}

/** Python factor_text ile aynı biçim: ×0,979. */
export function factorText(value: string): string {
  return `×${(Math.round(Number(value) * 1000) / 1000).toFixed(3).replace(".", ",")}`;
}

function scaleNote(row: DetailRow): string | null {
  if (!row.scaleFactor || Number(row.scaleFactor) === 1) return null;
  const base = `Not: fiyat geçmişi ${factorText(row.scaleFactor)} düzeltildi (temettü/bölünme); rakamlar öneri ölçeğinde`;
  if (row.lastRawClose && row.lastRawCloseDate) {
    return `${base}, son gerçek kapanış ${formatMoney(row.lastRawClose)} (${shortDay(row.lastRawCloseDate)}).`;
  }
  return `${base}.`;
}

export function reportText(input: {
  total: number;
  bought: number;
  skipped: number;
  expired: number;
  pending: number;
}): string {
  return [
    "📈 Karne",
    `Sinyal: ${input.total}`,
    `Aldın: ${input.bought}`,
    `Almadın: ${input.skipped}`,
    `Süresi doldu: ${input.expired}`,
    `Cevapsız: ${input.pending}`,
    "Haftalık karne (sonuçlar, kıyaslar) her pazar 20:00'de mesajla gelir.",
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
