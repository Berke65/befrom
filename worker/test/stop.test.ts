import { describe, expect, it } from "vitest";
import { parseCallback } from "../src/flow";
import { callbackStep, handleUpdate, type Database } from "../src/handle";
import { holdAlert, type Query } from "../src/sql";
import { HOLD_ALREADY_TEXT, HOLD_MISSING_TEXT } from "../src/stop";

// 21.12.2026 00:30 TR = 20.12 21:30 UTC: susturma tarihi TR günüdür.
const NOW = new Date("2026-12-20T21:30:00Z");

function holdUpdate(data = "h:55") {
  return {
    update_id: 9,
    callback_query: { id: "cb", data, message: { message_id: 77, chat: { id: 1 } } },
  };
}

function harness(result: Record<string, unknown>) {
  const batches: Query[][] = [];
  const calls: { method: string; body: Record<string, unknown> }[] = [];
  const db: Database = {
    query: async () => [],
    transaction: async (queries) => {
      batches.push(queries);
      return [result];
    },
  };
  const ctx = {
    db,
    chatId: "1",
    now: NOW,
    telegram: async (method: string, body: Record<string, unknown>) => {
      calls.push({ method, body });
    },
  };
  return { batches, calls, ctx };
}

describe("stop uyarısı: Tutuyorum", () => {
  it("parses h: and names the step", () => {
    expect(parseCallback("h:55")).toEqual({ kind: "hold", alertId: 55 });
    expect(parseCallback("h:x")).toBeNull();
    expect(callbackStep("h:55")).toBe("stop.hold");
  });

  it("snoozes with the update claim and the Istanbul date, keeps only Sattım", async () => {
    const { batches, calls, ctx } = harness({
      claimed: true, applied: true, found: true, asset_id: 3, symbol: "ALARK.IS", asset_type: "stock",
    });
    await handleUpdate(holdUpdate(), ctx);
    expect(batches).toHaveLength(1);
    const query = batches[0][0];
    expect(query.text).toContain("processed_updates");
    expect(query.text).toContain("snoozed_on IS NULL");
    expect(query.text).toContain("EXISTS (SELECT 1 FROM claimed)");
    expect(query.values).toEqual([9, 55, "2026-12-21"]);
    expect(calls.map((call) => call.method)).toEqual([
      "answerCallbackQuery",
      "editMessageReplyMarkup",
      "sendMessage",
    ]);
    expect(calls[1].body.reply_markup).toEqual({
      inline_keyboard: [[{ text: "Sattım", callback_data: "s:3" }]],
    });
    expect(calls[2].body.text).toBe(
      "🔕 ALARK stop uyarısı 5 seans susturuldu (%3 daha düşerse yine uyarırım).",
    );
  });

  it("says already snoozed on a second press and missing when the row is gone", async () => {
    const already = harness({ claimed: true, applied: false, found: true, asset_id: 3, symbol: "ALARK.IS", asset_type: "stock" });
    await handleUpdate(holdUpdate(), already.ctx);
    expect(already.calls.at(-1)?.body.text).toBe(HOLD_ALREADY_TEXT);

    const missing = harness({ claimed: true, applied: false, found: false, asset_id: null, symbol: null, asset_type: null });
    await handleUpdate(holdUpdate(), missing.ctx);
    expect(missing.calls.at(-1)?.body.text).toBe(HOLD_MISSING_TEXT);
  });

  it("does nothing more for a repeated Telegram update", async () => {
    const { calls, ctx } = harness({ claimed: false, applied: false, found: true });
    await handleUpdate(holdUpdate(), ctx);
    expect(calls.map((call) => call.method)).toEqual(["answerCallbackQuery"]);
  });

  it("uses each parameter with one type", () => {
    const query = holdAlert(1, 2, "2026-12-21");
    expect(query.text).toContain("$1::bigint");
    expect(query.text).toContain("$2::bigint");
    expect(query.text).toContain("$3::date");
    expect(query.values).toHaveLength(3);
  });
});
