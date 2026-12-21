import {
  EXPIRED_TEXT,
  LATER_SALE_TEXT,
  boughtText,
  cashIsShort,
  confirmKeyboard,
  decisionKeyboard,
  forceKeyboard,
  formatQuantity,
  formatTry,
  lineTotal,
  needsPriceConfirm,
  parseCallback,
  parseQtyPrice,
  undoKeyboard,
  withinLate,
  withinUndo,
} from "./flow";
import { withStep } from "./errors";
import { displayName, isMenuCommand, MENU_KEYBOARD } from "./menu";
import {
  CHAT_STATE_SQL,
  DECISION_SQL,
  buyDecision,
  claimOnly,
  clearChat,
  saveChat,
  skipDecision,
  undoDecision,
  type Query,
} from "./sql";
import { onHold } from "./stop";
import { onTradeCallback, showMenu, tryTradeText } from "./trade";

export interface Database {
  query(text: string, values?: unknown[]): Promise<Record<string, unknown>[]>;
  transaction(queries: Query[]): Promise<Record<string, unknown>[]>;
}

export interface HandlerContext {
  db: Database;
  chatId: string;
  now: Date;
  telegram(method: string, body: Record<string, unknown>): Promise<void>;
}

interface DecisionRow {
  signalId: number;
  status: string;
  decidedAt: string | null;
  messageId: number | null;
  assetId: number;
  assetType: string;
  symbol: string;
  signalPrice: string;
  suggestedQuantity: string;
  cash: string | null;
  laterSale: boolean;
}

interface ChatPayload {
  signalId?: number;
  quantity?: string;
  price?: string;
  custom?: boolean;
}

export async function handleUpdate(
  update: Record<string, unknown>,
  ctx: HandlerContext,
): Promise<void> {
  const callback = update.callback_query as Record<string, unknown> | undefined;
  if (callback) {
    await withStep("callback.answer", () => ctx.telegram("answerCallbackQuery", {
      callback_query_id: callback.id,
    }));
  }
  const chat = chatOf(update);
  if (chat === null || String(chat) !== ctx.chatId) return;

  const updateId = Number(update.update_id);
  if (callback) {
    await withStep(
      callbackStep(String(callback.data ?? "")),
      () => onCallback(callback, updateId, chat, ctx),
    );
    return;
  }
  const message = update.message as Record<string, unknown> | undefined;
  const text = typeof message?.text === "string" ? message.text.trim() : "";
  if (!text) return;
  if (text === "/iptal") {
    await withStep("command.cancel", async () => {
      await ctx.db.transaction([clearChat(updateId, chat)]);
      await ctx.telegram("sendMessage", { chat_id: chat, text: "İşlem iptal edildi." });
    });
    return;
  }
  if (text === "/start" || text.startsWith("/start ") || text.startsWith("/start@")) {
    await withStep("command.start", () => ctx.telegram("sendMessage", {
      chat_id: chat,
      text: "Alt menü hazır.",
      reply_markup: MENU_KEYBOARD,
    }));
    return;
  }
  if (isMenuCommand(text)) {
    await withStep(menuStep(text), () => showMenu(text, chat, ctx));
    return;
  }
  await withStep("text.route", () => onText(text, updateId, chat, ctx));
}

const DECISION_STEPS: Record<string, string> = {
  b: "decision.buy",
  y: "decision.buy",
  f: "decision.different",
  s: "decision.skip",
  u: "decision.undo",
  l: "decision.late",
};

/** Log için adım adı: callback verisinden. */
export function callbackStep(data: string): string {
  const parsed = parseCallback(data);
  if (!parsed) return "callback.unknown";
  if (parsed.kind === "sell") return "trade.sell_start";
  if (parsed.kind === "detail") return "menu.detail";
  if (parsed.kind === "manual") return "trade.manual";
  if (parsed.kind === "today") return "trade.today";
  if (parsed.kind === "hold") return "stop.hold";
  if (parsed.kind === "confirm") return parsed.signalId === 0 ? "trade.confirm" : "decision.confirm";
  return DECISION_STEPS[parsed.code] ?? "decision.unknown";
}

/** Log için adım adı: alt menü düğmesinden. */
export function menuStep(text: string): string {
  if (text === "📊 Portföyüm") return "menu.portfolio";
  if (text === "👻 Kaçırdıklarım") return "menu.missed";
  if (text === "📈 Karne") return "menu.report";
  return "menu.add";
}

async function onCallback(
  callback: Record<string, unknown>,
  updateId: number,
  chat: number,
  ctx: HandlerContext,
): Promise<void> {
  const parsed = parseCallback(String(callback.data ?? ""));
  if (!parsed) return;
  if (parsed.kind === "hold") {
    await onHold(parsed.alertId, updateId, chat, callback, ctx);
    return;
  }
  if (
    parsed.kind === "sell"
    || parsed.kind === "detail"
    || parsed.kind === "manual"
    || parsed.kind === "today"
    || (parsed.kind === "confirm" && parsed.signalId === 0)
  ) {
    await onTradeCallback(parsed, updateId, chat, ctx);
    return;
  }
  const row = await loadDecision(ctx.db, parsed.signalId);
  if (!row) {
    await ctx.db.transaction([claimOnly(updateId)]);
    return;
  }
  const messageId = messageIdOf(callback) ?? row.messageId;

  if (parsed.kind === "confirm") {
    await onConfirm(parsed.yes, parsed.signalId, updateId, chat, row, ctx);
    return;
  }

  if (parsed.code === "l") {
    if (row.status === "expired" && withinLate(row.decidedAt, ctx.now) && messageId) {
      await ctx.telegram("editMessageText", {
        chat_id: chat,
        message_id: messageId,
        text: EXPIRED_TEXT,
        reply_markup: decisionKeyboard(row.signalId),
      });
      await ctx.db.transaction([claimOnly(updateId)]);
      return;
    }
    await ctx.db.transaction([claimOnly(updateId)]);
    await ctx.telegram("sendMessage", { chat_id: chat, text: "Bu sinyal için ek süre doldu." });
    return;
  }

  if (parsed.code === "u") {
    await undo(row, updateId, chat, messageId, ctx);
    return;
  }

  if (parsed.code === "f") {
    if (!openForChoice(row, ctx.now)) {
      await refuseClosed(updateId, chat, ctx);
      return;
    }
    await ctx.db.transaction([
      saveChat({ updateId, chatId: chat, state: "diff_qty", payload: { signalId: row.signalId } }),
    ]);
    await ctx.telegram("sendMessage", {
      chat_id: chat,
      text: "Kaç adet ve hangi fiyattan aldın? Örnek: 50 46,10",
    });
    return;
  }

  if (parsed.code === "s") {
    if (!openForChoice(row, ctx.now)) {
      await refuseClosed(updateId, chat, ctx);
      return;
    }
    const [result] = await ctx.db.transaction([skipDecision(updateId, row.signalId, chat)]);
    if (result?.applied && messageId) {
      await ctx.telegram("editMessageText", {
        chat_id: chat,
        message_id: messageId,
        text: "❌ Almadın, takipte",
        reply_markup: undoKeyboard(row.signalId),
      });
    }
    return;
  }

  if (parsed.code === "b" || parsed.code === "y") {
    await chooseBuy(parsed.code === "y", row, updateId, chat, messageId, ctx);
  }
}

async function chooseBuy(
  force: boolean,
  row: DecisionRow,
  updateId: number,
  chat: number,
  messageId: number | null,
  ctx: HandlerContext,
): Promise<void> {
  const chatRow = await loadChat(ctx.db, chat, ctx.now);
  let quantity = row.suggestedQuantity;
  let price = row.signalPrice;
  let status: "bought" | "bought_different" = "bought";
  const forced = force
    && chatRow?.payload.signalId === row.signalId
    && chatRow.payload.quantity
    && chatRow.payload.price;
  if (forced && chatRow?.payload.quantity && chatRow.payload.price) {
    quantity = chatRow.payload.quantity;
    price = chatRow.payload.price;
    if (chatRow.payload.custom) status = "bought_different";
  }
  if (!force && !openForChoice(row, ctx.now)) {
    await refuseClosed(updateId, chat, ctx);
    return;
  }
  if (!force && cashIsShort(row.cash, quantity, price)) {
    await ctx.db.transaction([
      saveChat({
        updateId,
        chatId: chat,
        state: "cash_warn",
        payload: { signalId: row.signalId, quantity, price, custom: false },
      }),
    ]);
    await ctx.telegram("sendMessage", {
      chat_id: chat,
      text: `Nakit yetmiyor. ${formatQuantity(row.assetType, row.symbol, quantity)} × ${formatTry(price)}`,
      reply_markup: forceKeyboard(row.signalId),
    });
    return;
  }
  const [result] = await ctx.db.transaction([
    buyDecision({
      updateId,
      assetId: row.assetId,
      quantity,
      price,
      signalId: row.signalId,
      status,
      chatId: chat,
    }),
  ]);
  if (result?.applied && messageId) {
    await ctx.telegram("editMessageText", {
      chat_id: chat,
      message_id: messageId,
      text: boughtText(row.assetType, row.symbol, quantity, price),
      reply_markup: undoKeyboard(row.signalId),
    });
  }
}

async function undo(
  row: DecisionRow,
  updateId: number,
  chat: number,
  messageId: number | null,
  ctx: HandlerContext,
): Promise<void> {
  if (!withinUndo(row.decidedAt, ctx.now)) {
    await ctx.db.transaction([claimOnly(updateId)]);
    await ctx.telegram("sendMessage", {
      chat_id: chat,
      text: "Bu kararı değiştirmek için 24 saat doldu.",
    });
    return;
  }
  const [result] = await ctx.db.transaction([undoDecision(updateId, row.signalId)]);
  if (result?.blocked) {
    await ctx.telegram("sendMessage", { chat_id: chat, text: LATER_SALE_TEXT });
    return;
  }
  if (result?.applied && messageId) {
    await ctx.telegram("editMessageText", {
      chat_id: chat,
      message_id: messageId,
      text: "Karar geri alındı. Yeniden seç.",
      reply_markup: decisionKeyboard(row.signalId),
    });
  }
}

async function onConfirm(
  yes: boolean,
  signalId: number,
  updateId: number,
  chat: number,
  row: DecisionRow,
  ctx: HandlerContext,
): Promise<void> {
  const chatRow = await loadChat(ctx.db, chat, ctx.now);
  if (!yes || !chatRow || chatRow.payload.signalId !== signalId) {
    await ctx.db.transaction([clearChat(updateId, chat)]);
    await ctx.telegram("sendMessage", { chat_id: chat, text: "İşlem iptal edildi." });
    return;
  }
  if (chatRow.state === "diff_band") {
    await ctx.db.transaction([
      saveChat({
        updateId,
        chatId: chat,
        state: "diff_summary",
        payload: chatRow.payload,
      }),
    ]);
    await ctx.telegram("sendMessage", {
      chat_id: chat,
      text: summaryText(row, String(chatRow.payload.quantity), String(chatRow.payload.price)),
      reply_markup: confirmKeyboard(signalId, "Onayla"),
    });
    return;
  }
  if (chatRow.state === "diff_summary" || chatRow.state === "cash_warn") {
    const quantity = String(chatRow.payload.quantity);
    const price = String(chatRow.payload.price);
    if (chatRow.state === "diff_summary" && cashIsShort(row.cash, quantity, price)) {
      await ctx.db.transaction([
        saveChat({
          updateId,
          chatId: chat,
          state: "cash_warn",
          payload: { ...chatRow.payload, custom: true },
        }),
      ]);
      await ctx.telegram("sendMessage", {
        chat_id: chat,
        text: "Nakit yetmiyor.",
        reply_markup: forceKeyboard(signalId),
      });
      return;
    }
    const [result] = await ctx.db.transaction([
      buyDecision({
        updateId,
        assetId: row.assetId,
        quantity,
        price,
        signalId,
        status: "bought_different",
        chatId: chat,
      }),
    ]);
    if (result?.applied && row.messageId) {
      await ctx.telegram("editMessageText", {
        chat_id: chat,
        message_id: row.messageId,
        text: boughtText(row.assetType, row.symbol, quantity, price),
        reply_markup: undoKeyboard(signalId),
      });
    }
  }
}

async function onText(text: string, updateId: number, chat: number, ctx: HandlerContext): Promise<void> {
  if (await tryTradeText(text, updateId, chat, ctx)) return;
  await withStep("decision.text", () => onDecisionText(text, updateId, chat, ctx));
}

async function onDecisionText(
  text: string,
  updateId: number,
  chat: number,
  ctx: HandlerContext,
): Promise<void> {
  const chatRow = await loadChat(ctx.db, chat, ctx.now);
  if (!chatRow || chatRow.state !== "diff_qty" || chatRow.payload.signalId === undefined) return;
  const row = await loadDecision(ctx.db, chatRow.payload.signalId);
  if (!row) return;
  const parsed = parseQtyPrice(text, row.assetType);
  if ("error" in parsed) {
    await ctx.telegram("sendMessage", { chat_id: chat, text: parsed.error });
    return;
  }
  const payload = { signalId: row.signalId, quantity: parsed.quantity, price: parsed.price };
  if (needsPriceConfirm(parsed.price, row.signalPrice)) {
    await ctx.db.transaction([
      saveChat({ updateId, chatId: chat, state: "diff_band", payload }),
    ]);
    await ctx.telegram("sendMessage", {
      chat_id: chat,
      text: "Fiyat sinyalden %20'den fazla farklı. Devam edeyim mi?",
      reply_markup: confirmKeyboard(row.signalId, "Evet"),
    });
    return;
  }
  await ctx.db.transaction([
    saveChat({ updateId, chatId: chat, state: "diff_summary", payload }),
  ]);
  await ctx.telegram("sendMessage", {
    chat_id: chat,
    text: summaryText(row, parsed.quantity, parsed.price),
    reply_markup: confirmKeyboard(row.signalId, "Onayla"),
  });
}

function summaryText(row: DecisionRow, quantity: string, price: string): string {
  const total = formatTry(lineTotal(quantity, price));
  const name = row.assetType === "crypto" ? "" : ` ${displayName(row.symbol, row.assetType)}`;
  return `${formatQuantity(row.assetType, row.symbol, quantity)}${name} × ${formatTry(price)} = ${total} kaydedeyim mi?`;
}

function openForChoice(row: DecisionRow, now: Date): boolean {
  if (row.status === "pending") return true;
  return row.status === "expired" && withinLate(row.decidedAt, now);
}

async function refuseClosed(updateId: number, chat: number, ctx: HandlerContext): Promise<void> {
  await ctx.db.transaction([claimOnly(updateId)]);
  await ctx.telegram("sendMessage", { chat_id: chat, text: "Bu sinyal için ek süre doldu." });
}

async function loadDecision(db: Database, signalId: number): Promise<DecisionRow | null> {
  const [row] = await db.query(DECISION_SQL, [signalId]);
  if (!row) return null;
  return {
    signalId: Number(row.signal_id),
    status: String(row.status),
    decidedAt: row.decided_at ? String(row.decided_at) : null,
    messageId: row.telegram_message_id === null || row.telegram_message_id === undefined
      ? null
      : Number(row.telegram_message_id),
    assetId: Number(row.asset_id),
    assetType: String(row.asset_type),
    symbol: String(row.symbol),
    signalPrice: String(row.signal_price),
    suggestedQuantity: String(row.suggested_quantity),
    cash: row.cash === null || row.cash === undefined ? null : String(row.cash),
    laterSale: Boolean(row.later_sale),
  };
}

async function loadChat(
  db: Database,
  chatId: number,
  now: Date,
): Promise<{ state: string; payload: ChatPayload } | null> {
  const [row] = await db.query(CHAT_STATE_SQL, [chatId]);
  if (!row) return null;
  if (new Date(String(row.expires_at)).getTime() <= now.getTime()) return null;
  const payload = typeof row.payload === "string" ? JSON.parse(row.payload) : row.payload;
  return { state: String(row.state), payload: payload as ChatPayload };
}

function chatOf(update: Record<string, unknown>): number | null {
  const callback = update.callback_query as Record<string, unknown> | undefined;
  const message = (callback?.message ?? update.message) as Record<string, unknown> | undefined;
  const chat = message?.chat as Record<string, unknown> | undefined;
  return typeof chat?.id === "number" ? chat.id : null;
}

function messageIdOf(callback: Record<string, unknown>): number | null {
  const message = callback.message as Record<string, unknown> | undefined;
  return typeof message?.message_id === "number" ? message.message_id : null;
}
