import { describe, expect, it } from "vitest";
import { OVERSELL_TEXT, exceeds, istanbulDate, parseCallback, parseDate } from "../src/flow";
import { handleUpdate, type Database } from "../src/handle";
import {
  detailText,
  displayName,
  formatMoney,
  formatPct,
  missedLine,
  missedText,
  portfolioText,
  reportText,
  type DetailRow,
  type MissedRow,
} from "../src/menu";
import { insertTrade } from "../src/sql";

const NOW = new Date("2026-12-03T22:00:00Z");

describe("menü metinleri", () => {
  it("formats money, percent, and the missed line", () => {
    expect(formatMoney("9992.5")).toBe("9.992,50 TL");
    expect(formatMoney("50000")).toBe("50.000 TL");
    expect(formatPct("12.7")).toBe("%12,7");
    expect(displayName("AHGAZ.IS", "stock")).toBe("AHGAZ");
    expect(missedLine(missed())).toBe(
      "#42 AHGAZ (03.12, süresi doldu) → alsaydın şu an +412 TL (%12,7) 🟢 · stopa %4,1",
    );
    expect(missedLine(missed({
      signalId: 7,
      symbol: "XAG_GRAM",
      assetType: "commodity",
      signalDate: "2026-12-01",
      decisionStatus: "skipped",
      shadowStatus: "closed",
      exitReason: "stop",
      exitDate: "2026-12-04",
      netPnl: "-20",
      netPct: "-3.1",
      stopDistancePct: null,
    }))).toBe("#7 Gümüş (01.12, almadın) → stop oldu 04.12: alsaydın -20 TL (-%3,1) 🔴");
    expect(missedLine(missed({ shadowStatus: "waiting_entry", netPnl: null, netPct: null })))
      .toBe("#42 AHGAZ (03.12, süresi doldu) → giriş bekleniyor");
    expect(missedLine(missed({ shadowStatus: null, netPnl: null, netPct: null })))
      .toContain("giriş bekleniyor");
    expect(missedLine(missed({ netPnl: null, netPct: null }))).toContain("son fiyat yok");
    expect(missedLine(missed({
      shadowStatus: "closed",
      exitReason: "horizon",
      exitDate: "2027-01-02",
      netPnl: "55.5",
      netPct: "1.2",
    }))).toBe("#42 AHGAZ (03.12, süresi doldu) → vade doldu 02.01: alsaydın +55,50 TL (%1,2) 🟢");
  });

  it("says the missed list includes commission and totals every missed signal", () => {
    const text = missedText([missed()], 12, "-150.25");
    expect(text).toContain("👻 Kaçırdıklarım (komisyon dahil)");
    expect(text).toContain("Son 1 tanesi gösteriliyor.");
    expect(text).toContain("Toplam: -150,25 TL");
    expect(missedText([], 0, null)).toBe("Kaçırılan sinyal yok.");
  });

  it("shows the entry, today, extremes, stop, net result and benchmark in the detail", () => {
    const text = detailText(detail());
    expect(text.split("\n")).toEqual([
      "#1 AHGAZ · süresi doldu",
      "Önerilen: 46,24 TL (03.12 kapanışı)",
      "Giriş: 46,24 TL (04.12 açılışı)",
      "Bugün: 43,96 TL (18.12 kapanışı)",
      "En yüksek: 49,10 TL · En düşük: 43,50 TL",
      "Stop: 42 TL · olmadı · stopa %4,46",
      "Alsaydın: -169,52 TL (-%5,32), komisyon dahil, tek yön %0,2",
      "Kıyas (BIST 100, aynı dönem): %1,5",
    ]);
    const closed = detailText(detail({
      shadowStatus: "closed",
      exitReason: "stop",
      exitDate: "2026-12-18",
      markPrice: "42",
      stopDistancePct: null,
    }));
    expect(closed).toContain("Çıkış: 42 TL (stop oldu, 18.12)");
    expect(closed).toContain("Stop: 42 TL · oldu");
    const waiting = detailText(detail({ shadowStatus: "waiting_entry", entryDate: null, entryPrice: null }));
    expect(waiting).toContain("Giriş: bekleniyor");
    expect(detailText(detail({ benchmarkPct: null }))).toContain("aynı dönem): yok");
  });

  it("adds the price-scale note only when the factor is not 1", () => {
    expect(detailText(detail({ scaleFactor: "1.00000000" }))).not.toContain("Not:");
    expect(detailText(detail({ scaleFactor: null }))).not.toContain("Not:");
    const text = detailText(detail({
      scaleFactor: "0.97900000",
      lastRawClose: "43.05",
      lastRawCloseDate: "2026-12-18",
    }));
    expect(text.split("\n").at(-1)).toBe(
      "Not: fiyat geçmişi ×0,979 düzeltildi (temettü/bölünme); rakamlar öneri ölçeğinde, son gerçek kapanış 43,05 TL (18.12).",
    );
    expect(detailText(detail({ scaleFactor: "0.5" }))).toContain("×0,500 düzeltildi");
  });

  it("shows positions, cash, and an empty book", () => {
    const text = portfolioText([{
      assetId: 3,
      symbol: "AHGAZ.IS",
      assetType: "stock",
      quantity: "70",
      marketValue: "3236.8",
      unrealizedPnl: "120",
      unrealizedPnlPct: "3.85",
    }], null, NOW);
    expect(text).toContain("AHGAZ");
    expect(text).toContain("70 lot");
    expect(text).toContain("Nakit girilmedi");
    expect(portfolioText([], null, NOW)).toBe("Portföy boş.");
    const report = reportText({ total: 12, bought: 5, skipped: 4, expired: 2, pending: 1 });
    expect(report).toContain("Almadın: 4");
    expect(report).toContain("Süresi doldu: 2");
    expect(report).toContain("Cevapsız: 1");
    expect(report).toContain("Haftalık karne (sonuçlar, kıyaslar) her pazar 20:00'de mesajla gelir.");
    expect(report).not.toContain("yakında");
  });

  it("parses menu callbacks and Istanbul dates", () => {
    expect(parseCallback("s:3")).toEqual({ kind: "sell", assetId: 3 });
    expect(parseCallback("m:in")).toEqual({ kind: "manual", code: "in" });
    expect(parseCallback("k:42")).toEqual({ kind: "detail", signalId: 42 });
    expect(parseCallback("t:today")).toEqual({ kind: "today" });
    expect(parseCallback("c:0:y")).toEqual({ kind: "confirm", signalId: 0, yes: true });
    expect("s:3".length).toBeLessThanOrEqual(64);
    expect(parseDate("03.12.2026")).toBe("2026-12-03");
    expect(parseDate("bugün")).toBe("today");
    expect(istanbulDate(NOW)).toBe("2026-12-04");
    expect(exceeds("11", "10.00000000")).toBe(true);
    expect(exceeds("10", "10.00000000")).toBe(false);
  });

  it("rejects an oversized sell inside the insert", () => {
    const query = insertTrade({
      updateId: 7,
      txType: "sell",
      assetId: 3,
      quantity: "11",
      price: "5",
      txDate: "2026-12-04",
      chatId: 1,
      force: false,
    });
    expect(query.text).toContain("processed_updates");
    expect(query.text).toContain("ON CONFLICT DO NOTHING");
    expect(query.text).toContain("v_positions");
    expect(query.text).toContain(">= $4::numeric");
    expect(query.text).toContain("'manual'");
    expect(query.values[1]).toBe("sell");
  });
});

describe("işlem ekle ve satış", () => {
  it("walks a manual buy through symbol, amount, today, and confirm", async () => {
    const chats: Record<string, unknown>[] = [];
    const calls: { method: string; body: Record<string, unknown> }[] = [];
    const batches: { text: string; values: unknown[] }[][] = [];
    const db: Database = {
      query: async (text) => {
        if (text.includes("chat_state")) return chats;
        if (text.includes("FROM assets")) {
          return [{ id: 3, symbol: "AHGAZ.IS", asset_type: "stock" }];
        }
        if (text.includes("v_cash")) return [];
        return [];
      },
      transaction: async (queries) => {
        batches.push(queries);
        if (queries[0].text.includes("INSERT INTO chat_state")) {
          chats[0] = {
            state: queries[0].values[2],
            payload: JSON.parse(String(queries[0].values[3])),
            expires_at: "2099-01-01T00:00:00Z",
          };
        }
        return [{ claimed: true, applied: true, reason: null }];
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
    await handleUpdate(textUpdate(1, "➕ İşlem ekle"), ctx);
    expect(JSON.stringify(calls.at(-1)?.body.reply_markup)).toContain("m:buy");
    expect(JSON.stringify(calls.at(-1)?.body.reply_markup)).toContain("m:in");
    await handleUpdate(callbackUpdate(2, "m:buy"), ctx);
    expect(calls.at(-1)?.body.text).toContain("AHGAZ");
    await handleUpdate(textUpdate(3, "AHGAZ"), ctx);
    await handleUpdate(textUpdate(4, "50 46,10"), ctx);
    expect(calls.at(-1)?.body.text).toContain("03.12.2026");
    await handleUpdate(callbackUpdate(5, "t:today"), ctx);
    expect(calls.at(-1)?.body.text).toContain("04.12.2026");
    expect(calls.at(-1)?.body.text).toContain("Kaydedeyim mi?");
    await handleUpdate(callbackUpdate(6, "c:0:y"), ctx);
    const insert = batches.at(-1)?.[0];
    expect(insert?.text).toContain("INSERT INTO transactions");
    expect(insert?.text).toContain("'manual'");
    expect(insert?.values[1]).toBe("buy");
    expect(insert?.values[5]).toBe("2026-12-04");
    expect(calls.at(-1)?.body.text).toContain("Kaydettim.");
  });

  it("refuses a portfolio sell larger than the holding", async () => {
    const chats: Record<string, unknown>[] = [];
    const calls: { method: string; body: Record<string, unknown> }[] = [];
    const db: Database = {
      query: async (text) => {
        if (text.includes("chat_state")) return chats;
        if (text.includes("WHERE asset_id = $1") && text.includes("symbol")) {
          return [{ asset_id: 3, symbol: "AHGAZ.IS", asset_type: "stock", quantity: "10" }];
        }
        if (text.includes("v_positions")) return [{ quantity: "10" }];
        return [];
      },
      transaction: async (queries) => {
        if (queries[0].text.includes("INSERT INTO chat_state")) {
          chats[0] = {
            state: queries[0].values[2],
            payload: JSON.parse(String(queries[0].values[3])),
            expires_at: "2099-01-01T00:00:00Z",
          };
        }
        return [{ claimed: true, applied: false, reason: "oversell" }];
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
    await handleUpdate(callbackUpdate(2, "s:3"), ctx);
    expect(calls.at(-1)?.body.text).toContain("Elde 10 lot");
    await handleUpdate(textUpdate(3, "11 48,50"), ctx);
    expect(calls.at(-1)?.body.text).toBe(OVERSELL_TEXT);
  });

  it("puts the permanent keyboard on /start", async () => {
    const calls: { method: string; body: Record<string, unknown> }[] = [];
    const db: Database = {
      query: async () => [],
      transaction: async () => [],
    };
    await handleUpdate(textUpdate(1, "/start"), {
      db,
      chatId: "1",
      now: NOW,
      telegram: async (method, body) => { calls.push({ method, body }); },
    });
    const keyboard = calls[0].body.reply_markup as { keyboard: { text: string }[][] };
    expect(keyboard.keyboard[0].map((button) => button.text)).toEqual([
      "📊 Portföyüm",
      "👻 Kaçırdıklarım",
    ]);
    expect(keyboard.keyboard[1].map((button) => button.text)).toEqual(["📈 Karne", "➕ İşlem ekle"]);
  });
});

function callbackUpdate(updateId: number, data: string) {
  return {
    update_id: updateId,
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

function missed(overrides: Partial<MissedRow> = {}): MissedRow {
  return {
    signalId: 42,
    symbol: "AHGAZ.IS",
    assetType: "stock",
    signalDate: "2026-12-03",
    decisionStatus: "expired",
    shadowStatus: "open",
    exitReason: null,
    exitDate: null,
    netPnl: "412",
    netPct: "12.7",
    stopDistancePct: "4.1",
    ...overrides,
  };
}

function detail(overrides: Partial<DetailRow> = {}): DetailRow {
  return {
    signalId: 1,
    symbol: "AHGAZ.IS",
    assetType: "stock",
    decisionStatus: "expired",
    signalDate: "2026-12-03",
    signalPrice: "46.24000000",
    stopPrice: "42.00000000",
    shadowStatus: "open",
    entryDate: "2026-12-04",
    entryPrice: "46.24000000",
    exitDate: null,
    exitReason: null,
    markDate: "2026-12-18",
    markPrice: "43.96000000",
    maxHigh: "49.10000000",
    minLow: "43.50000000",
    feeRate: "0.002000",
    netPct: "-5.3200",
    netPnl: "-169.52",
    benchmarkPct: "1.5000",
    stopDistancePct: "4.4586",
    ...overrides,
  };
}
