import { describe, expect, it, vi } from "vitest";
import { claimAuthWarning, dispatchOnceWithRetry, runDueSlots } from "../src/dispatch";
import { dueSlots, shouldDispatch, shouldWarnAuth } from "../src/schedule";
import type { Database } from "../src/handle";

describe("takvim", () => {
  it("lists the Friday evening jobs and keeps Saturday BIST off", () => {
    const fridayClose = new Date("2026-12-04T15:30:00Z");
    const names = dueSlots(fridayClose).map((item) => item.slot);
    expect(names).toContain("bist 2026-12-04 18:30");
    expect(names).not.toContain("crypto 2026-12-04 21:00");

    const fridayFinal = new Date("2026-12-04T18:00:00Z");
    const finalBist = dueSlots(fridayFinal).find((item) => item.job === "bist");
    expect(finalBist?.final).toBe(true);
    expect(finalBist?.slot).toBe("bist 2026-12-04 18:30");

    const saturdayEvening = new Date("2026-12-05T18:00:00Z");
    expect(dueSlots(saturdayEvening).map((item) => item.job)).toEqual(["crypto"]);
  });

  it("does not dispatch a finished slot or a run that started within 30 minutes", () => {
    const now = new Date("2026-12-04T16:00:00Z");
    expect(shouldDispatch({ status: "done", dispatchedAt: "2026-12-04T15:30:00Z" }, now, false)).toBe(false);
    expect(shouldDispatch({
      status: "dispatched",
      dispatchedAt: new Date(now.getTime() - 10 * 60 * 1000).toISOString(),
    }, now, false)).toBe(false);
    expect(shouldDispatch({
      status: "running",
      dispatchedAt: new Date(now.getTime() - 31 * 60 * 1000).toISOString(),
    }, now, false)).toBe(true);
  });

  it("retries a waiting BIST slot after an hour and again at the last attempt", () => {
    const now = new Date("2026-12-04T16:20:00Z");
    const recent = new Date(now.getTime() - 40 * 60 * 1000).toISOString();
    expect(shouldDispatch({ status: "waiting", dispatchedAt: recent }, now, false)).toBe(false);
    const hourAgo = new Date(now.getTime() - 61 * 60 * 1000).toISOString();
    expect(shouldDispatch({ status: "waiting", dispatchedAt: hourAgo }, now, false)).toBe(true);
    expect(shouldDispatch({ status: "waiting", dispatchedAt: recent }, now, true)).toBe(true);
  });
});

describe("dispatch", () => {
  it("retries a failed GitHub call once", async () => {
    const statuses = [500, 204];
    const fetchFn = vi.fn(async () => new Response(null, { status: statuses.shift() ?? 500 }));
    const status = await dispatchOnceWithRetry(fetchFn, "token", {
      job: "crypto",
      slot: "crypto 2026-12-05 21:00",
      final: false,
    });
    expect(status).toBe(204);
    expect(fetchFn).toHaveBeenCalledTimes(2);
    const body = JSON.parse(String(fetchFn.mock.calls[0][1]?.body));
    expect(body.inputs.slot).toBe("crypto 2026-12-05 21:00");
  });

  it("sends the auth warning once per day", async () => {
    const inserted: string[] = [];
    const db: Database = {
      query: async (text, values) => {
        if (text.includes("DO NOTHING")) {
          const key = String(values?.[0]);
          if (inserted.includes(key)) return [];
          inserted.push(key);
          return [{ slot_key: key }];
        }
        return [];
      },
      transaction: async () => [],
    };
    const now = new Date("2026-12-07T09:00:00Z");
    expect(await claimAuthWarning(db, now)).toBe(true);
    expect(await claimAuthWarning(db, now)).toBe(false);
    expect(shouldWarnAuth(401)).toBe(true);
    expect(shouldWarnAuth(204)).toBe(false);

    const notified: string[] = [];
    const fetchFn = vi.fn(async () => new Response("", { status: 401 }));
    await runDueSlots(db, fetchFn, "token", new Date("2026-12-06T06:00:00Z"), async () => {
      notified.push("sent");
    });
    expect(notified).toEqual(["sent"]);
  });
});
