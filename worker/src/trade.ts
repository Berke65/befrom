import {
  OVERSELL_TEXT,
  cashIsShort,
  exceeds,
  formatQuantity,
  istanbulDate,
  parseAmount,
  parseDate,
  parseQtyPrice,
  type ParsedCallback,
} from "./flow";
import {
  detailText,
  displayName,
  kindKeyboard,
  manualForceKeyboard,
  missedText,
  portfolioText,
  reportText,
  sellKeyboard,
  todayKeyboard,
  tradeConfirmKeyboard,
  tradeSaved,
  tradeSummary,
  detailKeyboard,
  normalizeSymbol,
  type MissedRow,
  type MissedSummary,
  type PositionRow,
} from "./menu";
import {
  ASSET_SEARCH_SQL,
  CASH_SQL,
  CHAT_STATE_SQL,
  HELD_SQL,
  MISSED_DETAIL_SQL,
  POSITION_SQL,
  MISSED_LIST_SQL,
  POSITIONS_SQL,
  REPORT_SQL,
  clearChat,
  insertTrade,
  saveChat,
} from "./sql";
import { withStep } from "./errors";
import type { Database, HandlerContext } from "./handle";

const TRADE_STATES = new Set([
  "sell_qty",
  "sell_summary",
  "manual_symbol",
  "manual_qty",
  "manual_cash",
  "manual_amount",
  "manual_date",
  "manual_summary",
]);

interface TradePayload {
  kind?: "buy" | "sell" | "deposit" | "withdraw";
  assetId?: number;
  symbol?: string;
  assetType?: string;
  quantity?: string;
  price?: string;
  txDate?: string;
  force?: boolean;
}

interface AssetHit {
  id: number;
  symbol: string;
  assetType: string;
}

export function isTradeState(state: string): boolean {
  return TRADE_STATES.has(state);
}

export async function showMenu(text: string, chat: number, ctx: HandlerContext): Promise<void> {
  if (text === "📊 Portföyüm") {
    await sendPortfolio(chat, ctx);
    return;
  }
  if (text === "👻 Kaçırdıklarım") {
    await sendMissed(chat, ctx);
    return;
  }
  if (text === "📈 Karne") {
    await sendReport(chat, ctx);
    return;
  }
  await ctx.telegram("sendMessage", {
    chat_id: chat,
    text: "Ne ekleyeyim?",
    reply_markup: kindKeyboard(),
  });
}

export async function onTradeCallback(
  parsed: ParsedCallback,
  updateId: number,
  chat: number,
  ctx: HandlerContext,
): Promise<void> {
  if (parsed.kind === "sell") {
    await startSell(parsed.assetId, updateId, chat, ctx);
    return;
  }
  if (parsed.kind === "detail") {
    await sendDetail(parsed.signalId, chat, ctx);
    return;
  }
  if (parsed.kind === "manual") {
    await onManualCode(parsed.code, updateId, chat, ctx);
    return;
  }
  if (parsed.kind === "today") {
    await onToday(updateId, chat, ctx);
    return;
  }
  if (parsed.kind === "confirm" && parsed.signalId === 0) {
    await onTradeConfirm(parsed.yes, updateId, chat, ctx);
  }
}

export async function tryTradeText(
  text: string,
  updateId: number,
  chat: number,
  ctx: HandlerContext,
): Promise<boolean> {
  const current = await withStep("trade.state", () => readChat(ctx.db, chat, ctx.now));
  if (!current || !isTradeState(current.state)) return false;
  const payload = current.payload;
  if (current.state === "manual_symbol") {
    await withStep("trade.symbol", () => onSymbol(text, payload, updateId, chat, ctx));
    return true;
  }
  if (current.state === "sell_qty" || current.state === "manual_qty") {
    const state = current.state;
    await withStep("trade.qty", () => onQtyPrice(text, state, payload, updateId, chat, ctx));
    return true;
  }
  if (current.state === "manual_amount") {
    await withStep("trade.amount", () => onAmount(text, payload, updateId, chat, ctx));
    return true;
  }
  if (current.state === "manual_date") {
    await withStep("trade.date", () => onTypedDate(text, payload, updateId, chat, ctx));
    return true;
  }
  await withStep("trade.state", () => ctx.telegram("sendMessage", {
    chat_id: chat,
    text: "Butona bas veya /iptal yaz.",
  }));
  return true;
}

async function sendPortfolio(chat: number, ctx: HandlerContext): Promise<void> {
  const rows = (await ctx.db.query(POSITIONS_SQL)).map(positionFrom);
  const cashRows = await ctx.db.query(CASH_SQL);
  const cash = cashRows.length === 0 ? null : String(cashRows[0].cash);
  const markup = rows.length === 0 ? undefined : sellKeyboard(rows);
  await ctx.telegram("sendMessage", {
    chat_id: chat,
    text: portfolioText(rows, cash, ctx.now),
    reply_markup: markup,
  });
}

async function sendMissed(chat: number, ctx: HandlerContext): Promise<void> {
  const raw = await ctx.db.query(MISSED_LIST_SQL);
  const rows = raw.map(missedFrom);
  await ctx.telegram("sendMessage", {
    chat_id: chat,
    text: missedText(rows, missedSummaryFrom(raw[0])),
    reply_markup: rows.length === 0 ? undefined : detailKeyboard(rows),
  });
}

async function sendReport(chat: number, ctx: HandlerContext): Promise<void> {
  const [row] = await ctx.db.query(REPORT_SQL);
  await ctx.telegram("sendMessage", {
    chat_id: chat,
    text: reportText({
      total: Number(row?.total ?? 0),
      bought: Number(row?.bought ?? 0),
      skipped: Number(row?.skipped ?? 0),
      expired: Number(row?.expired ?? 0),
      pending: Number(row?.pending ?? 0),
    }),
  });
}

async function sendDetail(signalId: number, chat: number, ctx: HandlerContext): Promise<void> {
  const [row] = await ctx.db.query(MISSED_DETAIL_SQL, [signalId]);
  if (!row) {
    await ctx.telegram("sendMessage", { chat_id: chat, text: "Bu sinyal kaçırılanlarda yok." });
    return;
  }
  await ctx.telegram("sendMessage", {
    chat_id: chat,
    text: detailText({
      signalId: Number(row.signal_id),
      symbol: String(row.symbol),
      assetType: String(row.asset_type),
      decisionStatus: String(row.decision_status),
      signalDate: String(row.signal_date),
      signalPrice: String(row.signal_price),
      stopPrice: String(row.stop_price),
      shadowStatus: textOrNull(row.shadow_status),
      entryDate: textOrNull(row.entry_date),
      entryPrice: textOrNull(row.entry_price),
      exitDate: textOrNull(row.exit_date),
      exitReason: textOrNull(row.exit_reason),
      markDate: textOrNull(row.mark_date),
      markPrice: textOrNull(row.mark_price),
      maxHigh: textOrNull(row.max_high),
      minLow: textOrNull(row.min_low),
      feeRate: textOrNull(row.fee_rate),
      netPct: textOrNull(row.net_return_pct),
      netPnl: textOrNull(row.net_pnl_try),
      benchmarkPct: textOrNull(row.benchmark_return_pct),
      stopDistancePct: textOrNull(row.stop_distance_pct),
      scaleFactor: textOrNull(row.scale_factor),
      lastRawClose: textOrNull(row.last_raw_close),
      lastRawCloseDate: textOrNull(row.last_raw_close_date),
    }),
  });
}

async function startSell(assetId: number, updateId: number, chat: number, ctx: HandlerContext): Promise<void> {
  const [position] = await ctx.db.query(POSITION_SQL, [assetId]);
  if (!position) {
    await ctx.telegram("sendMessage", { chat_id: chat, text: "Bu varlıkta açık pozisyon yok." });
    return;
  }
  await remember(updateId, chat, ctx, "sell_qty", {
    kind: "sell",
    assetId,
    symbol: String(position.symbol),
    assetType: String(position.asset_type),
  });
  const held = formatQuantity(
    String(position.asset_type),
    String(position.symbol),
    String(position.quantity),
  );
  await ctx.telegram("sendMessage", {
    chat_id: chat,
    text: `Elde ${held}. Kaç adet ve hangi fiyattan sattın? Örnek: 20 48,50`,
  });
}

async function onManualCode(
  code: "buy" | "sell" | "in" | "out" | "y",
  updateId: number,
  chat: number,
  ctx: HandlerContext,
): Promise<void> {
  if (code === "y") {
    const current = await readChat(ctx.db, chat, ctx.now);
    if (!current || current.state !== "manual_cash") {
      await ctx.telegram("sendMessage", { chat_id: chat, text: "Açık bir işlem yok." });
      return;
    }
    await remember(updateId, chat, ctx, "manual_date", { ...current.payload, force: true });
    await askDate(chat, ctx);
    return;
  }
  if (code === "in" || code === "out") {
    await remember(updateId, chat, ctx, "manual_amount", {
      kind: code === "in" ? "deposit" : "withdraw",
    });
    await ctx.telegram("sendMessage", { chat_id: chat, text: "Ne kadar? Örnek: 5000" });
    return;
  }
  await remember(updateId, chat, ctx, "manual_symbol", { kind: code });
  await ctx.telegram("sendMessage", { chat_id: chat, text: "Hangi sembol? Örnek: AHGAZ" });
}

async function onSymbol(
  text: string,
  payload: TradePayload,
  updateId: number,
  chat: number,
  ctx: HandlerContext,
): Promise<void> {
  const picked = await findAsset(ctx.db, text);
  if (picked.kind === "none") {
    await ctx.telegram("sendMessage", { chat_id: chat, text: "Bunu tanımıyorum. Sembolü tekrar yaz." });
    return;
  }
  if (picked.kind === "many") {
    const names = picked.rows.map((row) => displayName(row.symbol, row.assetType)).join(", ");
    await ctx.telegram("sendMessage", { chat_id: chat, text: `Hangisi? ${names}` });
    return;
  }
  await remember(updateId, chat, ctx, "manual_qty", {
    ...payload,
    assetId: picked.row.id,
    symbol: picked.row.symbol,
    assetType: picked.row.assetType,
  });
  const verb = payload.kind === "sell" ? "sattın" : "aldın";
  await ctx.telegram("sendMessage", {
    chat_id: chat,
    text: `Kaç adet ve hangi fiyattan ${verb}? Örnek: 50 46,10`,
  });
}

async function onQtyPrice(
  text: string,
  state: string,
  payload: TradePayload,
  updateId: number,
  chat: number,
  ctx: HandlerContext,
): Promise<void> {
  const verb = payload.kind === "sell" ? "sattın" : "aldın";
  const parsed = parseQtyPrice(text, payload.assetType ?? "", verb);
  if ("error" in parsed) {
    await ctx.telegram("sendMessage", { chat_id: chat, text: parsed.error });
    return;
  }
  if (payload.kind === "sell" && payload.assetId !== undefined) {
    const held = await heldQuantity(ctx.db, payload.assetId);
    if (exceeds(parsed.quantity, held)) {
      await ctx.telegram("sendMessage", { chat_id: chat, text: OVERSELL_TEXT });
      return;
    }
  }
  const next = { ...payload, quantity: parsed.quantity, price: parsed.price };
  if (payload.kind === "buy") {
    const cash = await cashValue(ctx.db);
    if (cashIsShort(cash, parsed.quantity, parsed.price)) {
      await remember(updateId, chat, ctx, "manual_cash", next);
      await ctx.telegram("sendMessage", {
        chat_id: chat,
        text: "Nakit yetmiyor.",
        reply_markup: manualForceKeyboard(),
      });
      return;
    }
  }
  if (state === "sell_qty") {
    await showSummary(updateId, chat, ctx, { ...next, txDate: istanbulDate(ctx.now) }, "sell_summary");
    return;
  }
  await remember(updateId, chat, ctx, "manual_date", next);
  await askDate(chat, ctx);
}

async function onAmount(
  text: string,
  payload: TradePayload,
  updateId: number,
  chat: number,
  ctx: HandlerContext,
): Promise<void> {
  const parsed = parseAmount(text);
  if ("error" in parsed) {
    await ctx.telegram("sendMessage", { chat_id: chat, text: parsed.error });
    return;
  }
  await remember(updateId, chat, ctx, "manual_date", {
    ...payload,
    quantity: parsed.amount,
    price: "1",
  });
  await askDate(chat, ctx);
}

async function onTypedDate(
  text: string,
  payload: TradePayload,
  updateId: number,
  chat: number,
  ctx: HandlerContext,
): Promise<void> {
  const parsed = parseDate(text);
  if (typeof parsed !== "string") {
    await ctx.telegram("sendMessage", { chat_id: chat, text: parsed.error });
    return;
  }
  const txDate = parsed === "today" ? istanbulDate(ctx.now) : parsed;
  await showSummary(updateId, chat, ctx, { ...payload, txDate }, "manual_summary");
}

async function onToday(updateId: number, chat: number, ctx: HandlerContext): Promise<void> {
  const current = await readChat(ctx.db, chat, ctx.now);
  if (!current || current.state !== "manual_date") {
    await ctx.telegram("sendMessage", { chat_id: chat, text: "Açık bir işlem yok." });
    return;
  }
  await showSummary(
    updateId,
    chat,
    ctx,
    { ...current.payload, txDate: istanbulDate(ctx.now) },
    "manual_summary",
  );
}

async function onTradeConfirm(
  yes: boolean,
  updateId: number,
  chat: number,
  ctx: HandlerContext,
): Promise<void> {
  const current = await readChat(ctx.db, chat, ctx.now);
  const ready = current !== null && (current.state === "manual_summary" || current.state === "sell_summary");
  if (!current || !ready || !yes) {
    if (yes) {
      await ctx.telegram("sendMessage", { chat_id: chat, text: "Açık bir işlem yok." });
      return;
    }
    await ctx.db.transaction([clearChat(updateId, chat)]);
    await ctx.telegram("sendMessage", { chat_id: chat, text: "İşlem iptal edildi." });
    return;
  }
  const payload = current.payload;
  if (!payload.kind || !payload.quantity || !payload.price || !payload.txDate) {
    await ctx.db.transaction([clearChat(updateId, chat)]);
    await ctx.telegram("sendMessage", { chat_id: chat, text: "İşlem iptal edildi." });
    return;
  }
  const [result] = await ctx.db.transaction([
    insertTrade({
      updateId,
      txType: payload.kind,
      assetId: payload.assetId ?? null,
      quantity: payload.quantity,
      price: payload.price,
      txDate: payload.txDate,
      chatId: chat,
      force: Boolean(payload.force),
    }),
  ]);
  if (!result?.claimed) return;
  if (result.applied) {
    await ctx.telegram("sendMessage", {
      chat_id: chat,
      text: tradeSaved({
        kind: payload.kind,
        assetType: payload.assetType,
        symbol: payload.symbol,
        quantity: payload.quantity,
        price: payload.price,
        txDate: payload.txDate,
      }),
    });
    return;
  }
  if (result.reason === "oversell") {
    await ctx.telegram("sendMessage", { chat_id: chat, text: OVERSELL_TEXT });
    return;
  }
  if (result.reason === "cash") {
    await ctx.telegram("sendMessage", { chat_id: chat, text: "Nakit yetmiyor." });
    return;
  }
  await ctx.telegram("sendMessage", { chat_id: chat, text: "Kaydedemedim." });
}

async function showSummary(
  updateId: number,
  chat: number,
  ctx: HandlerContext,
  payload: TradePayload,
  state: "sell_summary" | "manual_summary",
): Promise<void> {
  if (!payload.kind || !payload.quantity || !payload.txDate) return;
  await remember(updateId, chat, ctx, state, payload);
  await ctx.telegram("sendMessage", {
    chat_id: chat,
    text: tradeSummary({
      kind: payload.kind,
      assetType: payload.assetType,
      symbol: payload.symbol,
      quantity: payload.quantity,
      price: payload.price,
      txDate: payload.txDate,
    }),
    reply_markup: tradeConfirmKeyboard(),
  });
}

async function askDate(chat: number, ctx: HandlerContext): Promise<void> {
  await ctx.telegram("sendMessage", {
    chat_id: chat,
    text: "Hangi gün? Örnek: 03.12.2026",
    reply_markup: todayKeyboard(),
  });
}

async function remember(
  updateId: number,
  chat: number,
  ctx: HandlerContext,
  state: string,
  payload: TradePayload,
): Promise<void> {
  await ctx.db.transaction([
    saveChat({ updateId, chatId: chat, state, payload }),
  ]);
}

async function findAsset(
  db: Database,
  text: string,
): Promise<{ kind: "one"; row: AssetHit } | { kind: "many"; rows: AssetHit[] } | { kind: "none" }> {
  const term = text.trim().replace(/[%_\\]/g, "");
  if (!term) return { kind: "none" };
  const metal = normalizeSymbol(term) === "gumus";
  const rows = (await db.query(ASSET_SEARCH_SQL, [term, metal])).map((row) => ({
    id: Number(row.id),
    symbol: String(row.symbol),
    assetType: String(row.asset_type),
  }));
  if (rows.length === 0) return { kind: "none" };
  const key = term.toUpperCase();
  const exact = rows.filter((row) => {
    const symbol = row.symbol.toUpperCase();
    return symbol === key
      || symbol.replace(/\.IS$/, "") === key
      || symbol.split("/")[0] === key
      || (metal && row.assetType === "commodity");
  });
  if (exact.length === 1) return { kind: "one", row: exact[0] };
  if (exact.length > 1) return { kind: "many", rows: exact };
  if (rows.length === 1) return { kind: "one", row: rows[0] };
  return { kind: "many", rows };
}

async function heldQuantity(db: Database, assetId: number): Promise<string> {
  const [row] = await db.query(HELD_SQL, [assetId]);
  return row ? String(row.quantity) : "0";
}

async function cashValue(db: Database): Promise<string | null> {
  const [row] = await db.query(CASH_SQL);
  if (!row || row.cash === null || row.cash === undefined) return null;
  return String(row.cash);
}

async function readChat(
  db: Database,
  chatId: number,
  now: Date,
): Promise<{ state: string; payload: TradePayload } | null> {
  const [row] = await db.query(CHAT_STATE_SQL, [chatId]);
  if (!row) return null;
  if (new Date(String(row.expires_at)).getTime() <= now.getTime()) return null;
  const payload = typeof row.payload === "string" ? JSON.parse(row.payload) : row.payload;
  return { state: String(row.state), payload: payload as TradePayload };
}

function positionFrom(row: Record<string, unknown>): PositionRow {
  return {
    assetId: Number(row.asset_id),
    symbol: String(row.symbol),
    assetType: String(row.asset_type),
    quantity: String(row.quantity),
    marketValue: textOrNull(row.market_value),
    unrealizedPnl: textOrNull(row.unrealized_pnl),
    unrealizedPnlPct: textOrNull(row.unrealized_pnl_pct),
    lastClose: textOrNull(row.last_close),
    lastCloseDate: textOrNull(row.last_close_date),
  };
}

function missedFrom(row: Record<string, unknown>): MissedRow {
  return {
    signalId: Number(row.signal_id),
    symbol: String(row.symbol),
    assetType: String(row.asset_type),
    signalDate: String(row.signal_date),
    decisionStatus: String(row.decision_status),
    shadowStatus: textOrNull(row.shadow_status),
    exitReason: textOrNull(row.exit_reason),
    exitDate: textOrNull(row.exit_date),
    netPnl: textOrNull(row.net_pnl_try),
    netPct: textOrNull(row.net_return_pct),
    stopDistancePct: textOrNull(row.stop_distance_pct),
    isRepeat: row.is_repeat === true,
  };
}

/** Toplamlar her satırda aynı (pencere fonksiyonu); satır yoksa hepsi sıfır. */
function missedSummaryFrom(row: Record<string, unknown> | undefined): MissedSummary {
  const count = (value: unknown) => (value === null || value === undefined ? 0 : Number(value));
  return {
    totalCount: count(row?.total_count),
    totalPnl: textOrNull(row?.total_pnl),
    closedCount: count(row?.closed_count),
    closedPnl: textOrNull(row?.closed_pnl),
    openCount: count(row?.open_count),
    openUnpriced: count(row?.open_unpriced),
    openPnl: textOrNull(row?.open_pnl),
    waitingCount: count(row?.waiting_count),
    repeatCount: count(row?.repeat_count),
    uniquePnl: textOrNull(row?.unique_pnl),
    hiddenCount: count(row?.hidden_count),
    hiddenPnl: textOrNull(row?.hidden_pnl),
    entryCount: count(row?.entry_count),
    entryCost: textOrNull(row?.entry_cost),
  };
}

function textOrNull(value: unknown): string | null {
  if (value === null || value === undefined) return null;
  return String(value);
}
