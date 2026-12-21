import { describe, expect, it } from "vitest";
import {
  STALE_LAG,
  TR_HOLIDAYS,
  closeLag,
  expectedCloseDate,
  isSessionDay,
} from "../src/calendar";
import { handleUpdate, type Database } from "../src/handle";
import {
  PORTFOLIO_PRICE_NOTE,
  closeDateText,
  portfolioText,
  type PositionRow,
} from "../src/menu";
import { POSITIONS_SQL } from "../src/sql";

/** Saatler sabit; hiçbir test gerçek saate bakmaz. TR = UTC+3. */
const MON_21_1000_TR = new Date("2026-12-21T07:00:00Z");
const FRI_18_1900_TR = new Date("2026-12-18T16:00:00Z");
const FRI_18_1700_TR = new Date("2026-12-18T14:00:00Z");
const SAT_19_1200_TR = new Date("2026-12-19T09:00:00Z");
const SUN_20_2300_TR = new Date("2026-12-20T20:00:00Z");

function position(overrides: Partial<PositionRow> = {}): PositionRow {
  return {
    assetId: 3,
    symbol: "TUPRS.IS",
    assetType: "stock",
    quantity: "10",
    marketValue: "2000",
    unrealizedPnl: "100",
    unrealizedPnlPct: "5.26",
    lastClose: "200",
    lastCloseDate: "2026-12-18",
    ...overrides,
  };
}

describe("seans takvimi (Europe/Istanbul)", () => {
  it("closes weekends and Turkish holidays", () => {
    expect(isSessionDay("2026-12-18")).toBe(true);
    expect(isSessionDay("2026-12-19")).toBe(false);
    expect(isSessionDay("2026-12-20")).toBe(false);
    expect(isSessionDay("2026-10-29")).toBe(false);
    expect(isSessionDay("2027-03-10")).toBe(false);
    expect(TR_HOLIDAYS).toContain("2027-01-01");
  });

  it("expects the previous session before 18:10 and on non-session days", () => {
    expect(expectedCloseDate("stock", FRI_18_1900_TR)).toBe("2026-12-18");
    expect(expectedCloseDate("stock", FRI_18_1700_TR)).toBe("2026-12-17");
    expect(expectedCloseDate("stock", SAT_19_1200_TR)).toBe("2026-12-18");
    expect(expectedCloseDate("commodity", SUN_20_2300_TR)).toBe("2026-12-18");
    expect(expectedCloseDate("stock", MON_21_1000_TR)).toBe("2026-12-18");
    // 1 Ocak 2027 cuma tatil: 2 Ocak cumartesi beklenen 31.12.
    expect(expectedCloseDate("stock", new Date("2027-01-02T09:00:00Z"))).toBe("2026-12-31");
    // Gece yarısı UTC ile TR günü ayrışır: 21.12 01:00 TR = 20.12 22:00 UTC.
    expect(expectedCloseDate("stock", new Date("2026-12-20T22:00:00Z"))).toBe("2026-12-18");
  });

  it("expects yesterday's UTC candle for crypto", () => {
    expect(expectedCloseDate("crypto", MON_21_1000_TR)).toBe("2026-12-20");
    // 21.12 01:00 TR hâlâ UTC 20.12: son kapanmış mum 19.12.
    expect(expectedCloseDate("crypto", new Date("2026-12-20T22:00:00Z"))).toBe("2026-12-19");
  });

  it("counts lag in sessions, skipping weekends and holidays", () => {
    expect(closeLag("stock", "2026-12-18", MON_21_1000_TR)).toBe(0);
    expect(closeLag("stock", "2026-12-18", SUN_20_2300_TR)).toBe(0);
    expect(closeLag("stock", "2026-12-17", MON_21_1000_TR)).toBe(1);
    expect(closeLag("stock", "2026-12-15", MON_21_1000_TR)).toBe(3);
    // Daha yeni kapanış (ör. 18:10-18:30 arası yazılmış) 0 sayılır.
    expect(closeLag("stock", "2026-12-18", FRI_18_1700_TR)).toBe(0);
    // 29.10 tatil: 28.10 kapanışı 30.10 akşamı 1 seans geride.
    expect(closeLag("stock", "2026-10-28", new Date("2026-10-30T16:00:00Z"))).toBe(1);
    // Ramazan Bayramı 2027 (09-11.03): 08.03 kapanışı 12.03 akşamı 1 seans.
    expect(closeLag("stock", "2027-03-08", new Date("2027-03-12T16:00:00Z"))).toBe(1);
    expect(closeLag("crypto", "2026-12-17", MON_21_1000_TR)).toBe(3);
  });
});

describe("Portföyüm fiyat tarihi", () => {
  it("writes the close date and that prices are daily closes", () => {
    const text = portfolioText([position()], "500", MON_21_1000_TR);
    expect(text).toContain("Son kapanış 200 TL (18.12 kapanışı)");
    expect(text).toContain("Değer 2.000 TL · +100 TL (%5,26)");
    expect(text).toContain(PORTFOLIO_PRICE_NOTE);
    expect(text).not.toContain("⚠️");
  });

  it("is not stale over a weekend", () => {
    expect(closeDateText("stock", "2026-12-18", SAT_19_1200_TR)).toBe("18.12 kapanışı");
    expect(closeDateText("stock", "2026-12-18", MON_21_1000_TR)).toBe("18.12 kapanışı");
  });

  it("marks a close 3+ sessions old as stale, also in the totals", () => {
    expect(STALE_LAG).toBe(3);
    expect(closeDateText("stock", "2026-12-16", MON_21_1000_TR)).toBe("16.12 kapanışı");
    expect(closeDateText("stock", "2026-12-15", MON_21_1000_TR)).toBe("15.12 kapanışı ⚠️ 3 işlem günü eski");
    expect(closeDateText("crypto", "2026-12-17", MON_21_1000_TR)).toBe("17.12 kapanışı ⚠️ 3 gün eski");
    const text = portfolioText([
      position({ lastCloseDate: "2026-12-15" }),
      position({ assetId: 4, symbol: "BTC/USDT", assetType: "crypto", lastCloseDate: "2026-12-20" }),
    ], null, MON_21_1000_TR);
    expect(text).toContain("Son kapanış 200 TL (15.12 kapanışı ⚠️ 3 işlem günü eski)");
    expect(text).toContain("(20.12 kapanışı)");
    expect(text.split("\n").at(-1)).toBe("⚠️ Eski fiyatlı pozisyon var; toplam o fiyatla hesaplandı.");
  });

  it("keeps 'Son fiyat yok' and skips the note when nothing is priced", () => {
    const text = portfolioText([position({
      marketValue: null,
      unrealizedPnl: null,
      unrealizedPnlPct: null,
      lastClose: null,
      lastCloseDate: null,
    })], null, MON_21_1000_TR);
    expect(text).toContain("Son fiyat yok");
    expect(text).not.toContain(PORTFOLIO_PRICE_NOTE);
  });

  it("reads last_close_date from v_positions in the menu", async () => {
    expect(POSITIONS_SQL).toContain("last_close_date::text AS last_close_date");
    const calls: { method: string; body: Record<string, unknown> }[] = [];
    const db: Database = {
      query: async (text) => {
        if (text.includes("FROM v_positions")) {
          return [{
            asset_id: 3,
            symbol: "TUPRS.IS",
            asset_type: "stock",
            quantity: "10",
            last_close: "200",
            last_close_date: "2026-12-11",
            market_value: "2000",
            unrealized_pnl: "-50",
            unrealized_pnl_pct: "-2.44",
          }];
        }
        if (text.includes("FROM v_cash")) return [{ cash: "1000" }];
        return [];
      },
      transaction: async () => [],
    };
    await handleUpdate({ update_id: 1, message: { text: "📊 Portföyüm", chat: { id: 1 } } }, {
      db,
      chatId: "1",
      now: MON_21_1000_TR,
      telegram: async (method, body) => { calls.push({ method, body }); },
    });
    const text = String(calls.at(-1)?.body.text);
    expect(text).toContain("Son kapanış 200 TL (11.12 kapanışı ⚠️ 5 işlem günü eski)");
    expect(text).toContain("Toplam değer: 3.000 TL");
  });
});
