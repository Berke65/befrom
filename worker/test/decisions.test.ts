import { describe, expect, it } from "vitest";
import {
  LATER_SALE_TEXT,
  cashIsShort,
  needsPriceConfirm,
  parseCallback,
  parseQtyPrice,
  withinLate,
} from "../src/flow";
import { handleUpdate, type Database } from "../src/handle";
import { buyDecision, undoDecision } from "../src/sql";

const NOW = new Date("2026-12-04T12:00:00Z");

function decision(overrides: Record<string, unknown> = {}) {
  return {
    signal_id: 42,
    status: "pending",
    quantity: null,
    price: null,
    decided_at: null,
    telegram_message_id: 9,
    transaction_id: null,
    asset_id: 3,
    signal_price: "46.24",
    suggested_quantity: "70",
    asset_type: "stock",
    symbol: "AHGAZ.IS",
    cash: null,
    later_sale: false,
    ...overrides,
  };
}

function harness(row: Record<string, unknown> | null, result: Record<string, unknown> = { applied: true, blocked: false }) {
  const batches: { text: string; values: unknown[] }[][] = [];
  const calls: { method: string; body: Record<string, unknown> }[] = [];
  const db: Database = {
    query: async (text) => {
      if (text.includes("chat_state")) return [];
      return row ? [row] : [];
    },
    transaction: async (queries) => {
      batches.push(queries);
      return [result];
    },
  };
  return { batches, calls, db, callsPush: calls };
}

describe("callback ve sayı", () => {
  it("parses decision and confirm callbacks", () => {
    expect(parseCallback("d:42:b")).toEqual({ kind: "decision", signalId: 42, code: "b" });
    expect(parseCallback("d:42:l")).toEqual({ kind: "decision", signalId: 42, code: "l" });
    expect(parseCallback("c:42:n")).toEqual({ kind: "confirm", signalId: 42, yes: false });
    expect(parseCallback("nope")).toBeNull();
    expect("d:42:b".length).toBeLessThanOrEqual(64);
  });

  it("accepts comma and dot, rejects a fractional stock lot", () => {
    expect(parseQtyPrice("50 46,10", "stock")).toEqual({ quantity: "50", price: "46.10" });
    expect(parseQtyPrice("1.5 46.10", "crypto")).toEqual({ quantity: "1.5", price: "46.10" });
    expect(parseQtyPrice("1,5 10", "stock")).toEqual({ error: "Hisse adedi tam sayı olmalı." });
    expect(parseQtyPrice("abc", "stock")).toHaveProperty("error");
  });

  it("asks when the price leaves the signal by more than 20 percent", () => {
    expect(needsPriceConfirm("50", "46.24")).toBe(false);
    expect(needsPriceConfirm("30", "46.24")).toBe(true);
  });
});

describe("yetki ve kayıt", () => {
  it("ignores a callback from another chat after answering it", async () => {
    const { batches, calls, db } = harness(decision());
    await handleUpdate(
      {
        update_id: 7,
        callback_query: {
          id: "cb",
          data: "d:42:b",
          message: { message_id: 9, chat: { id: 999 } },
        },
      },
      { db, chatId: "1", now: NOW, telegram: async (method, body) => { calls.push({ method, body }); } },
    );
    expect(calls.map((call) => call.method)).toEqual(["answerCallbackQuery"]);
    expect(batches).toEqual([]);
  });

  it("writes the buy and the update id in one transaction", async () => {
    const { batches, db } = harness(decision());
    await handleUpdate(callbackUpdate("d:42:b"), {
      db,
      chatId: "1",
      now: NOW,
      telegram: async () => {},
    });
    expect(batches).toHaveLength(1);
    const query = batches[0][0];
    expect(query.text).toContain("processed_updates");
    expect(query.text).toContain("ON CONFLICT DO NOTHING");
    expect(query.text).toContain("EXISTS (SELECT 1 FROM claimed)");
    expect(query.text).toContain("signal_decisions");
    expect(query.values[0]).toBe(7);
  });

  it("keeps the sale guard inside the undo transaction", () => {
    const query = undoDecision(7, 42);
    expect(query.text).toContain("processed_updates");
    expect(query.text).toContain("ON CONFLICT DO NOTHING");
    expect(query.text).toContain("sell.is_cancelled = false");
    expect(query.text).toContain("NOT EXISTS (SELECT 1 FROM blocked)");
    expect(buyDecision({
      updateId: 1,
      assetId: 1,
      quantity: "1",
      price: "1",
      signalId: 1,
      status: "bought",
      chatId: 1,
    }).text).toContain("EXISTS (SELECT 1 FROM claimed)");
  });

  it("refuses undo when a later sale blocked the transaction", async () => {
    const { calls, db } = harness(
      decision({ status: "bought", decided_at: "2026-12-04T10:00:00Z" }),
      { applied: false, blocked: true },
    );
    await handleUpdate(callbackUpdate("d:42:u"), {
      db,
      chatId: "1",
      now: NOW,
      telegram: async (method, body) => { calls.push({ method, body }); },
    });
    expect(calls.some((call) => call.body.text === LATER_SALE_TEXT)).toBe(true);
  });

  it("reopens a skipped decision on undo without requiring a transaction", async () => {
    const { calls, batches, db } = harness(
      decision({ status: "skipped", decided_at: "2026-12-04T10:00:00Z", transaction_id: null }),
      { claimed: true, applied: true, blocked: false },
    );
    await handleUpdate(callbackUpdate("d:42:u"), {
      db,
      chatId: "1",
      now: NOW,
      telegram: async (method, body) => { calls.push({ method, body }); },
    });
    const query = batches[0][0];
    expect(query.text).toContain("LEFT JOIN transactions");
    expect(query.text).toContain("decision.status = 'skipped'");
    const edit = calls.find((call) => call.method === "editMessageText");
    expect(edit?.body.text).toBe("Karar geri alındı. Yeniden seç.");
  });
});

describe("geç karar ve farklı aldım", () => {
  it("opens the three choices for an expired signal inside seven days", async () => {
    const { calls, db } = harness(decision({
      status: "expired",
      decided_at: "2026-12-01T12:00:00Z",
    }));
    await handleUpdate(callbackUpdate("d:42:l"), {
      db,
      chatId: "1",
      now: NOW,
      telegram: async (method, body) => { calls.push({ method, body }); },
    });
    const edit = calls.find((call) => call.method === "editMessageText");
    const row = (edit?.body.reply_markup as { inline_keyboard: { callback_data: string }[][] })
      .inline_keyboard[0];
    expect(row.map((button) => button.callback_data)).toEqual(["d:42:b", "d:42:f", "d:42:s"]);
    expect(withinLate("2026-12-01T12:00:00Z", NOW)).toBe(true);
    expect(withinLate("2026-11-01T12:00:00Z", NOW)).toBe(false);
  });

  it("rejects a late choice after seven days", async () => {
    const { calls, batches, db } = harness(decision({
      status: "expired",
      decided_at: "2026-11-01T12:00:00Z",
    }));
    await handleUpdate(callbackUpdate("d:42:b"), {
      db,
      chatId: "1",
      now: NOW,
      telegram: async (method, body) => { calls.push({ method, body }); },
    });
    expect(calls.some((call) => call.body.text === "Bu sinyal için ek süre doldu.")).toBe(true);
    expect(batches[0][0].text).not.toContain("INSERT INTO transactions");
  });

  it("walks a different buy from quantity to a price check", async () => {
    const chats: Record<string, unknown>[] = [];
    const db: Database = {
      query: async (text) => {
        if (text.includes("chat_state")) return chats;
        return [decision()];
      },
      transaction: async (queries) => {
        const payload = queries[0].values[3];
        if (typeof payload === "string") {
          chats[0] = { state: queries[0].values[2], payload: JSON.parse(payload), expires_at: "2099-01-01T00:00:00Z" };
        }
        return [{ applied: true, blocked: false }];
      },
    };
    const calls: { method: string; body: Record<string, unknown> }[] = [];
    const ctx = {
      db,
      chatId: "1",
      now: NOW,
      telegram: async (method: string, body: Record<string, unknown>) => { calls.push({ method, body }); },
    };
    await handleUpdate(callbackUpdate("d:42:f"), ctx);
    expect(calls.at(-1)?.body.text).toContain("50 46,10");
    await handleUpdate(textUpdate(8, "50 30"), ctx);
    expect(calls.at(-1)?.body.text).toContain("%20");
    expect(needsPriceConfirm("30", "46.24")).toBe(true);
    expect(cashIsShort(null, "50", "30")).toBe(false);
    expect(cashIsShort("100", "50", "30")).toBe(true);
  });
});

function callbackUpdate(data: string) {
  return {
    update_id: 7,
    callback_query: {
      id: "cb",
      data,
      message: { message_id: 9, chat: { id: 1 } },
    },
  };
}

function textUpdate(updateId: number, text: string) {
  return { update_id: updateId, message: { text, chat: { id: 1 } } };
}
