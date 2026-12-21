/**
 * Stop uyarısındaki "Tutuyorum" düğmesi (h:{alertId}).
 * Uyarı satırını o TR gününden itibaren susturur; 5 seans sayımı ve %3 daha
 * düşük fiyatta yeniden uyarı Python tarafındadır. "Sattım" mevcut s:{assetId}
 * satış akışıdır.
 */
import { istanbulDate } from "./flow";
import type { HandlerContext } from "./handle";
import { displayName } from "./menu";
import { holdAlert } from "./sql";

export const HOLD_MISSING_TEXT = "Bu uyarı artık geçerli değil.";
export const HOLD_ALREADY_TEXT = "Bu uyarı zaten susturulmuş.";

export function holdText(symbol: string, assetType: string): string {
  return `🔕 ${displayName(symbol, assetType)} stop uyarısı 5 seans susturuldu (%3 daha düşerse yine uyarırım).`;
}

export function sellOnlyKeyboard(assetId: number) {
  return { inline_keyboard: [[{ text: "Sattım", callback_data: `s:${assetId}` }]] };
}

function messageIdOf(callback: Record<string, unknown>): number | null {
  const message = callback.message as Record<string, unknown> | undefined;
  return typeof message?.message_id === "number" ? message.message_id : null;
}

export async function onHold(
  alertId: number,
  updateId: number,
  chat: number,
  callback: Record<string, unknown>,
  ctx: HandlerContext,
): Promise<void> {
  const [row] = await ctx.db.transaction([holdAlert(updateId, alertId, istanbulDate(ctx.now))]);
  if (!row?.claimed) return;
  if (!row.found) {
    await ctx.telegram("sendMessage", { chat_id: chat, text: HOLD_MISSING_TEXT });
    return;
  }
  if (!row.applied) {
    await ctx.telegram("sendMessage", { chat_id: chat, text: HOLD_ALREADY_TEXT });
    return;
  }
  const messageId = messageIdOf(callback);
  if (messageId !== null) {
    await ctx.telegram("editMessageReplyMarkup", {
      chat_id: chat,
      message_id: messageId,
      reply_markup: sellOnlyKeyboard(Number(row.asset_id)),
    });
  }
  await ctx.telegram("sendMessage", {
    chat_id: chat,
    text: holdText(String(row.symbol), String(row.asset_type)),
  });
}
