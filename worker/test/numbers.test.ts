import { describe, expect, it } from "vitest";
import {
  ambiguityText,
  istanbulDate,
  lineTotal,
  parseAmount,
  parseNumber,
  parseQtyPrice,
} from "../src/flow";
import { handleUpdate, type Database } from "../src/handle";
import { tradeSaved, tradeSummary } from "../src/menu";

const NOW = new Date("2026-12-15T10:00:00Z");
const ASK_1250 =
  "Bunu iki türlü okuyabilirim. 1250 mi, 1,25 mi? Lütfen noktasız (1250) ya da virgülle (1,25) yaz.";

describe("sayı kuralı: tek sayı", () => {
  it("reads dot as thousands and comma as decimal when both appear", () => {
    expect(parseNumber("13.000,50", "cash")).toEqual({ value: "13000.50" });
    expect(parseNumber("13.000,50", "qty")).toEqual({ value: "13000.50" });
    expect(parseNumber("1.234.567,8", "qty")).toEqual({ value: "1234567.8" });
  });

  it("reads a lone comma as decimal", () => {
    expect(parseNumber("103,80", "qty")).toEqual({ value: "103.80" });
    expect(parseNumber("103,80", "cash")).toEqual({ value: "103.80" });
    expect(parseNumber("1,250", "qty")).toEqual({ value: "1.250" });
  });

  it("reads several dots as thousands", () => {
    expect(parseNumber("1.000.000", "cash")).toEqual({ value: "1000000" });
    expect(parseNumber("1.000.000", "qty")).toEqual({ value: "1000000" });
  });

  it("reads a single dot in cash by the three-digit rule", () => {
    expect(parseNumber("13.000", "cash")).toEqual({ value: "13000" });
    expect(parseNumber("13.5", "cash")).toEqual({ value: "13.5" });
    expect(parseNumber("13.50", "cash")).toEqual({ value: "13.50" });
  });

  it("reads a single dot in quantity and price as decimal unless three digits follow", () => {
    expect(parseNumber("0.005", "qty")).toEqual({ value: "0.005" });
    expect(parseNumber("1.5", "qty")).toEqual({ value: "1.5" });
    expect(parseNumber("46.10", "qty")).toEqual({ value: "46.10" });
    expect(parseNumber("1.250", "qty")).toEqual({ ambiguous: { whole: "1250", decimal: "1,25" } });
    expect(parseNumber("13.000", "qty")).toEqual({ ambiguous: { whole: "13000", decimal: "13" } });
  });

  it("asks in cash when a lone comma has exactly three digits after it", () => {
    expect(parseNumber("13,000", "cash")).toEqual({ ambiguous: { whole: "13000", decimal: "13" } });
    expect(parseNumber("13,500", "cash")).toEqual({ ambiguous: { whole: "13500", decimal: "13,5" } });
    expect(parseNumber("13,50", "cash")).toEqual({ value: "13.50" });
    expect(parseNumber("0,500", "cash")).toEqual({ value: "0.500" });
  });

  it("keeps plain integers and rejects broken groups", () => {
    expect(parseNumber("5000", "cash")).toEqual({ value: "5000" });
    expect(parseNumber("31", "qty")).toEqual({ value: "31" });
    for (const bad of ["1.2.3", "1.00,5", "1,2,3", "12.34.567", "1,000.5", "abc", "", "-5", "1.", ",5"]) {
      expect(parseNumber(bad, "qty")).toBeNull();
      expect(parseNumber(bad, "cash")).toBeNull();
    }
  });
});

describe("belirsizlik sorusu", () => {
  it("builds the question with Turkish question words", () => {
    expect(ambiguityText({ whole: "1250", decimal: "1,25" })).toBe(ASK_1250);
    expect(ambiguityText({ whole: "13000", decimal: "13" })).toBe(
      "Bunu iki türlü okuyabilirim. 13000 mi, 13 mü? Lütfen 13000 ya da 13 olarak yaz.",
    );
    expect(ambiguityText({ whole: "2000", decimal: "2" })).toContain("2000 mi, 2 mi?");
    expect(ambiguityText({ whole: "1100", decimal: "1,1" })).toContain("1100 mü, 1,1 mi?");
  });

  it("asks for cash amounts written with a comma and three digits", () => {
    expect(parseAmount("13,000")).toEqual({
      error: "Bunu iki türlü okuyabilirim. 13000 mi, 13 mü? Lütfen 13000 ya da 13 olarak yaz.",
    });
    expect(parseAmount("13.000")).toEqual({ amount: "13000" });
    expect(parseAmount("13.000,50")).toEqual({ amount: "13000.50" });
    expect(parseAmount("13.5")).toEqual({ amount: "13.5" });
  });
});

describe("tek satırda adet ve fiyat", () => {
  it("applies the rule to each number on its own", () => {
    expect(parseQtyPrice("31 103,80", "stock")).toEqual({ quantity: "31", price: "103.80" });
    expect(parseQtyPrice("1.000 13.000,50", "stock")).toEqual({ error: "Bunu iki türlü okuyabilirim. 1000 mi, 1 mi? Lütfen 1000 ya da 1 olarak yaz." });
    expect(parseQtyPrice("0.005 2.000.000", "crypto")).toEqual({ quantity: "0.005", price: "2000000" });
    expect(parseQtyPrice("1.500 2.000.000,25", "stock")).toHaveProperty("error");
    expect(parseQtyPrice("50 1.250", "stock")).toEqual({ error: ASK_1250 });
    expect(parseQtyPrice("1.250 50", "crypto")).toEqual({ error: ASK_1250 });
    expect(parseQtyPrice("50 1,250", "crypto")).toEqual({ quantity: "50", price: "1.250" });
    expect(parseQtyPrice("50 1.2.3", "stock")).toEqual({ error: "Adet ve fiyatı anlayamadım. Örnek: 50 46,10" });
  });
});

describe("onay metni", () => {
  it("adds the total to buy and sell summaries but not to cash", () => {
    const buy = tradeSummary({
      kind: "buy",
      assetType: "stock",
      symbol: "ALARK.IS",
      quantity: "31",
      price: "103.80",
      txDate: "2026-12-15",
    });
    expect(buy).toBe("31 lot ALARK × 103,80 TL = 3.217,80 TL alış, 15.12.2026. Kaydedeyim mi?");
    expect(tradeSummary({
      kind: "sell",
      assetType: "stock",
      symbol: "ALARK.IS",
      quantity: "10",
      price: "1250",
      txDate: "2026-12-15",
    })).toContain("10 lot ALARK × 1.250 TL = 12.500 TL satış");
    expect(tradeSummary({ kind: "deposit", quantity: "13000", price: "1", txDate: "2026-12-15" }))
      .toBe("13.000 TL nakit girişi, 15.12.2026. Kaydedeyim mi?");
    expect(tradeSaved({
      kind: "buy",
      assetType: "stock",
      symbol: "ALARK.IS",
      quantity: "31",
      price: "103.80",
      txDate: "2026-12-15",
    })).toContain("= 3.217,80 TL alış");
  });

  it("computes the total exactly and rounds to kuruş", () => {
    expect(lineTotal("31", "103.80")).toBe("3217.80");
    expect(lineTotal("0.005", "2000000")).toBe("10000.00");
    expect(lineTotal("3", "0.1")).toBe("0.30");
    expect(lineTotal("0.333", "1.005")).toBe("0.33");
    expect(lineTotal("1", "0.005")).toBe("0.01");
  });
});

describe("Europe/Istanbul tarihi", () => {
  it("turns the day at Istanbul midnight, not UTC midnight", () => {
    expect(istanbulDate(new Date("2026-12-14T20:59:59Z"))).toBe("2026-12-14");
    expect(istanbulDate(new Date("2026-12-14T21:00:00Z"))).toBe("2026-12-15");
    expect(istanbulDate(new Date("2026-12-15T20:30:00Z"))).toBe("2026-12-15");
  });
});

type Call = { method: string; body: Record<string, unknown> };

function decisionRow(overrides: Record<string, unknown> = {}) {
  return {
    signal_id: 42,
    status: "pending",
    quantity: null,
    price: null,
    decided_at: null,
    telegram_message_id: 9,
    transaction_id: null,
    asset_id: 3,
    signal_price: "103.00",
    suggested_quantity: "30",
    asset_type: "stock",
    symbol: "ALARK.IS",
    cash: null,
    later_sale: false,
    ...overrides,
  };
}

function bot(options: {
  state?: string;
  payload?: Record<string, unknown>;
  expiresAt?: string;
  now?: Date;
  decision?: Record<string, unknown>;
}) {
  const chats: Record<string, unknown>[] = options.state
    ? [{
      state: options.state,
      payload: options.payload ?? {},
      expires_at: options.expiresAt ?? "2099-01-01T00:00:00Z",
    }]
    : [];
  const calls: Call[] = [];
  const saved: { state: unknown; payload: Record<string, unknown> }[] = [];
  const db: Database = {
    query: async (text) => {
      if (text.includes("FROM chat_state")) return chats;
      if (text.includes("FROM signal_decisions")) return options.decision ? [options.decision] : [];
      if (text.includes("FROM v_positions")) {
        return [{ asset_id: 3, symbol: "ALARK.IS", asset_type: "stock", quantity: "100000" }];
      }
      return [];
    },
    transaction: async (queries) => {
      const first = queries[0];
      if (first.text.includes("INSERT INTO chat_state")) {
        const payload = JSON.parse(String(first.values[3]));
        saved.push({ state: first.values[2], payload });
        chats[0] = { state: first.values[2], payload, expires_at: "2099-01-01T00:00:00Z" };
      }
      return [{ claimed: true, applied: true, blocked: false, reason: null }];
    },
  };
  const ctx = {
    db,
    chatId: "1",
    now: options.now ?? NOW,
    telegram: async (method: string, body: Record<string, unknown>) => {
      calls.push({ method, body });
    },
  };
  return { calls, saved, ctx, lastText: () => calls.at(-1)?.body.text };
}

function textUpdate(updateId: number, text: string) {
  return { update_id: updateId, message: { text, chat: { id: 1 } } };
}

function callbackUpdate(updateId: number, data: string) {
  return {
    update_id: updateId,
    callback_query: { id: "cb", data, message: { message_id: 9, chat: { id: 1 } } },
  };
}

describe("her giriş noktası aynı kuralı kullanır", () => {
  it("manual buy quantity and price", async () => {
    const b = bot({ state: "manual_qty", payload: { kind: "buy", assetId: 3, symbol: "ALARK.IS", assetType: "stock" } });
    await handleUpdate(textUpdate(1, "1.250 103,80"), b.ctx);
    expect(b.lastText()).toBe(ASK_1250);
    expect(b.saved).toHaveLength(0);
    await handleUpdate(textUpdate(2, "31 1.103,80"), b.ctx);
    expect(b.saved.at(-1)?.payload).toMatchObject({ quantity: "31", price: "1103.80" });
  });

  it("manual sell quantity and price", async () => {
    const b = bot({ state: "sell_qty", payload: { kind: "sell", assetId: 3, symbol: "ALARK.IS", assetType: "stock" } });
    await handleUpdate(textUpdate(1, "10 1.250"), b.ctx);
    expect(b.lastText()).toBe(ASK_1250);
    await handleUpdate(textUpdate(2, "10 103,80"), b.ctx);
    expect(b.lastText()).toContain("10 lot ALARK × 103,80 TL = 1.038 TL satış");
  });

  it("portfolio Sat button flow", async () => {
    const b = bot({});
    await handleUpdate(callbackUpdate(1, "s:3"), b.ctx);
    await handleUpdate(textUpdate(2, "2.000 103,80"), b.ctx);
    expect(b.lastText()).toBe("Bunu iki türlü okuyabilirim. 2000 mi, 2 mi? Lütfen 2000 ya da 2 olarak yaz.");
    await handleUpdate(textUpdate(3, "31 103,80"), b.ctx);
    expect(b.lastText()).toContain("31 lot ALARK × 103,80 TL = 3.217,80 TL satış");
  });

  it("Farklı aldım", async () => {
    const b = bot({ decision: decisionRow() });
    await handleUpdate(callbackUpdate(1, "d:42:f"), b.ctx);
    await handleUpdate(textUpdate(2, "31 103.800"), b.ctx);
    expect(b.lastText()).toBe("Bunu iki türlü okuyabilirim. 103800 mü, 103,8 mi? Lütfen noktasız (103800) ya da virgülle (103,8) yaz.");
    await handleUpdate(textUpdate(3, "31 103,80"), b.ctx);
    expect(b.lastText()).toBe("31 lot ALARK × 103,80 TL = 3.217,80 TL kaydedeyim mi?");
  });

  it("Aslında karar verdim, then a different buy", async () => {
    const b = bot({ decision: decisionRow({ status: "expired", decided_at: "2026-12-12T10:00:00Z" }) });
    await handleUpdate(callbackUpdate(1, "d:42:l"), b.ctx);
    expect(b.calls.some((call) => call.method === "editMessageText")).toBe(true);
    await handleUpdate(callbackUpdate(2, "d:42:f"), b.ctx);
    await handleUpdate(textUpdate(3, "1.250 103,80"), b.ctx);
    expect(b.lastText()).toBe(ASK_1250);
    await handleUpdate(textUpdate(4, "1250 103,80"), b.ctx);
    expect(b.lastText()).toBe("1250 lot ALARK × 103,80 TL = 129.750 TL kaydedeyim mi?");
  });

  it("nakit ekle and nakit çek", async () => {
    for (const kind of ["deposit", "withdraw"]) {
      const b = bot({ state: "manual_amount", payload: { kind } });
      await handleUpdate(textUpdate(1, "13,000"), b.ctx);
      expect(b.lastText()).toBe("Bunu iki türlü okuyabilirim. 13000 mi, 13 mü? Lütfen 13000 ya da 13 olarak yaz.");
      expect(b.saved).toHaveLength(0);
      await handleUpdate(textUpdate(2, "13.000"), b.ctx);
      expect(b.saved.at(-1)?.payload).toMatchObject({ kind, quantity: "13000" });
    }
  });
});

describe("chat_state süresi ctx.now ile", () => {
  const expiresAt = "2026-12-15T10:10:00Z";

  it("keeps a trade state before expiry and drops it after", async () => {
    const payload = { kind: "deposit" };
    const live = bot({ state: "manual_amount", payload, expiresAt, now: new Date("2026-12-15T10:09:59Z") });
    await handleUpdate(textUpdate(1, "5000"), live.ctx);
    expect(live.saved.at(-1)?.payload).toMatchObject({ quantity: "5000" });

    const late = bot({ state: "manual_amount", payload, expiresAt, now: new Date("2026-12-15T10:10:00Z") });
    await handleUpdate(textUpdate(1, "5000"), late.ctx);
    expect(late.saved).toHaveLength(0);
    expect(late.calls).toHaveLength(0);
  });

  it("keeps a Farklı aldım state before expiry and drops it after", async () => {
    const payload = { signalId: 42 };
    const live = bot({ state: "diff_qty", payload, expiresAt, now: new Date("2026-12-15T10:05:00Z"), decision: decisionRow() });
    await handleUpdate(textUpdate(1, "31 103,80"), live.ctx);
    expect(live.lastText()).toContain("kaydedeyim mi?");

    const late = bot({ state: "diff_qty", payload, expiresAt, now: new Date("2026-12-15T10:15:00Z"), decision: decisionRow() });
    await handleUpdate(textUpdate(1, "31 103,80"), late.ctx);
    expect(late.calls).toHaveLength(0);
  });
});
