import { describe, expect, it, vi } from "vitest";
import {
  claimAuthWarning,
  dispatchOnceWithRetry,
  dispatchWorkflow,
  githubFailureText,
  MISSING_TOKEN_TEXT,
  runDueSlots,
  startDispatch,
} from "../src/dispatch";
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
    expect(status.status).toBe(204);
    expect(fetchFn).toHaveBeenCalledTimes(2);
    const body = JSON.parse(String(fetchFn.mock.calls[0][1]?.body));
    expect(body.inputs.slot).toBe("crypto 2026-12-05 21:00");
  });

  it("sends the GitHub dispatch headers", async () => {
    const fetchFn = vi.fn(async () => new Response(null, { status: 204 }));
    await dispatchWorkflow(fetchFn, "dispatch-token", {
      job: "crypto",
      slot: "crypto 2026-12-05 21:00",
      final: false,
    });
    const headers = fetchFn.mock.calls[0][1]?.headers as Record<string, string>;
    expect(headers["User-Agent"]).toBe("befrom-worker");
    expect(headers.Accept).toBe("application/vnd.github+json");
    expect(headers["X-GitHub-Api-Version"]).toBe("2022-11-28");
    expect(headers.Authorization).toBe("Bearer dispatch-token");
  });

  it("does not call GitHub when the token is missing", async () => {
    const inserted: string[] = [];
    const db = claimDb(inserted);
    const fetchFn = vi.fn(async () => new Response(null, { status: 204 }));
    const notes: string[] = [];
    const notify = async (text: string) => {
      notes.push(text);
    };
    await startDispatch(db, fetchFn, "  ", new Date("2026-12-08T06:00:00Z"), notify);
    await startDispatch(db, fetchFn, undefined, new Date("2026-12-09T06:00:00Z"), notify);
    expect(fetchFn).not.toHaveBeenCalled();
    expect(notes).toEqual([MISSING_TOKEN_TEXT, MISSING_TOKEN_TEXT]);
  });

  it("explains 401, 403, 404 and 422 without the token", () => {
    const cases: Array<[number, string]> = [
      [401, "anahtar geçersiz/süresi dolmuş"],
      [403, "erişim reddedildi (yetki veya istek başlığı)"],
      [404, "workflow veya repo bulunamadı"],
      [422, "workflow input'u uyuşmuyor"],
    ];
    for (const [status, phrase] of cases) {
      const text = githubFailureText(status, `secret-token ${"y".repeat(250)}`, "secret-token");
      expect(shouldWarnAuth(status)).toBe(true);
      expect(text).toContain(`GitHub ${status}: ${phrase}`);
      expect(text).not.toContain("secret-token");
      const snippet = (text ?? "").split("\n")[1] ?? "";
      expect(snippet.length).toBe(200);
      expect(snippet.startsWith("***")).toBe(true);
    }
    const clipped = githubFailureText(401, "x".repeat(250), "");
    expect(clipped?.split("\n")[1]?.length).toBe(200);
    expect(clipped).not.toContain("x".repeat(201));
    expect(githubFailureText(500, "nope", "secret-token")).toBeNull();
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
    const fetchFn = vi.fn(async () => new Response("bad secret-token", { status: 401 }));
    const logs: string[] = [];
    const spy = vi.spyOn(console, "log").mockImplementation((line?: unknown) => {
      logs.push(String(line));
    });
    await runDueSlots(db, fetchFn, "secret-token", new Date("2026-12-06T06:00:00Z"), async (text) => {
      notified.push(text);
    });
    spy.mockRestore();
    expect(notified).toHaveLength(1);
    expect(notified[0]).toContain("anahtar geçersiz/süresi dolmuş");
    expect(notified[0]).toContain("bad ***");
    expect(notified[0]).not.toContain("secret-token");
    expect(logs.join("\n")).not.toContain("secret-token");
  });
});

function claimDb(inserted: string[]): Database {
  return {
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
}
