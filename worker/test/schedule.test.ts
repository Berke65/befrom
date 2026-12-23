import { describe, expect, it, vi } from "vitest";
import {
  claimAuthWarning,
  dispatchOnceWithRetry,
  dispatchTarget,
  dispatchWorkflow,
  githubFailureText,
  MISSING_TOKEN_TEXT,
  runDueSlots,
  startDispatch,
} from "../src/dispatch";
import { dueSlots, shouldDispatch, shouldWarnAuth } from "../src/schedule";
import type { Database } from "../src/handle";
import { runScheduled, type Env, type ScheduledDeps } from "../src/index";
import { MARK_DISPATCHED_SQL, SLOT_STATE_SQL } from "../src/sql";
import { FAKE_HOST, fakeDbUrl } from "./fake_db_url";

const SCHEDULED_DB_PASSWORD = ["db", "Passw0rd"].join("");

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

  it("lists the Sunday 04:00 backup until 07:00 and never on Saturday", () => {
    const start = dueSlots(new Date("2026-12-20T01:00:00Z")).find((item) => item.job === "backup");
    expect(start?.slot).toBe("backup 2026-12-20 04:00");
    expect(start?.final).toBe(false);
    const last = dueSlots(new Date("2026-12-20T04:00:00Z")).find((item) => item.job === "backup");
    expect(last?.final).toBe(true);
    expect(dueSlots(new Date("2026-12-20T04:15:00Z")).map((item) => item.job)).not.toContain("backup");
    expect(dueSlots(new Date("2026-12-20T00:45:00Z")).map((item) => item.job)).not.toContain("backup");
    expect(dueSlots(new Date("2026-12-19T01:00:00Z")).map((item) => item.job)).not.toContain("backup");
    expect(dueSlots(new Date("2026-12-21T01:00:00Z")).map((item) => item.job)).not.toContain("backup");
  });

  it("lists the Sunday 20:00 report until 21:00 only on Sundays", () => {
    // 27.12.2026 pazar; TR = UTC+3.
    const start = dueSlots(new Date("2026-12-27T17:00:00Z")).find((item) => item.job === "report");
    expect(start?.slot).toBe("report 2026-12-27 20:00");
    expect(start?.final).toBe(false);
    const last = dueSlots(new Date("2026-12-27T18:00:00Z")).find((item) => item.job === "report");
    expect(last?.final).toBe(true);
    expect(dueSlots(new Date("2026-12-27T18:15:00Z")).map((item) => item.job)).not.toContain("report");
    expect(dueSlots(new Date("2026-12-27T16:45:00Z")).map((item) => item.job)).not.toContain("report");
    expect(dueSlots(new Date("2026-12-26T17:00:00Z")).map((item) => item.job)).not.toContain("report");
    expect(dueSlots(new Date("2026-12-28T17:00:00Z")).map((item) => item.job)).not.toContain("report");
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

  it("sends the backup slot to backup.yml with only the slot input", async () => {
    const fetchFn = vi.fn(async () => new Response(null, { status: 204 }));
    const item = { job: "backup" as const, slot: "backup 2026-12-20 04:00", final: false };
    await dispatchWorkflow(fetchFn, "token", item);
    expect(String(fetchFn.mock.calls[0][0])).toBe(
      "https://api.github.com/repos/Berke65/befrom/actions/workflows/backup.yml/dispatches",
    );
    expect(JSON.parse(String(fetchFn.mock.calls[0][1]?.body))).toEqual({
      ref: "main",
      inputs: { slot: "backup 2026-12-20 04:00" },
    });
    expect(dispatchTarget({ job: "crypto", slot: "crypto 2026-12-20 09:00", final: false })).toEqual({
      workflow: "scan.yml",
      inputs: { mode: "crypto", slot: "crypto 2026-12-20 09:00" },
    });
    // scan.yml mode seçeneklerinde "report" olmalı (yoksa GitHub 422; tests/test_backup_gate.py).
    expect(dispatchTarget({ job: "report", slot: "report 2026-12-27 20:00", final: false })).toEqual({
      workflow: "scan.yml",
      inputs: { mode: "report", slot: "report 2026-12-27 20:00" },
    });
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
        if (text === MARK_DISPATCHED_SQL) return [{ slot_key: String(values?.[0]) }];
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
      if (text === MARK_DISPATCHED_SQL) return [{ slot_key: String(values?.[0]) }];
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

const SCHEDULED_ENV: Env = {
  DATABASE_URL: fakeDbUrl({ user: "user", password: SCHEDULED_DB_PASSWORD }),
  TELEGRAM_TOKEN: "123:abcTOKEN",
  TELEGRAM_CHAT_ID: "1",
  TELEGRAM_WEBHOOK_SECRET: "hook-secret",
  GITHUB_DISPATCH_TOKEN: "ghs_scheduledTokenValue1234567890",
};

function slotDb(log: string[], fail?: Error, clock: { now: Date } = { now: new Date(0) }): Database {
  const slots = new Map<string, string>();
  const warnings: string[] = [];
  return {
    query: async (text, values) => {
      if (fail) throw fail;
      const key = String(values?.[0]);
      if (text === SLOT_STATE_SQL) {
        log.push(`state ${key}`);
        const at = slots.get(key);
        return at ? [{ status: "dispatched", dispatched_at: at }] : [];
      }
      if (text === MARK_DISPATCHED_SQL) {
        log.push(`mark ${key}`);
        slots.set(key, clock.now.toISOString());
        return [{ slot_key: key }];
      }
      if (text.includes("DO NOTHING")) {
        if (warnings.includes(key)) return [];
        warnings.push(key);
        return [{ slot_key: key }];
      }
      return [];
    },
    transaction: async () => [],
  };
}

function scheduledDeps(db: Database, fetchFn: typeof fetch, notified: string[]): ScheduledDeps {
  return {
    database: () => db,
    fetchFn,
    notify: async (_env, text) => {
      notified.push(text);
    },
  };
}

function captureLogs(): { errors: string[]; restore: () => void } {
  const errors: string[] = [];
  const errorSpy = vi.spyOn(console, "error").mockImplementation((line?: unknown) => {
    errors.push(String(line));
  });
  const logSpy = vi.spyOn(console, "log").mockImplementation(() => undefined);
  return {
    errors,
    restore: () => {
      errorSpy.mockRestore();
      logSpy.mockRestore();
    },
  };
}

describe("runScheduled: try/catch davranışı değiştirmez", () => {
  it("returns the same dispatched slots on success and logs nothing", async () => {
    const log: string[] = [];
    const notified: string[] = [];
    const fetchFn = vi.fn(async () => new Response(null, { status: 204 }));
    const logs = captureLogs();
    const now = new Date("2026-12-06T06:00:00Z");
    const sent = await runScheduled(SCHEDULED_ENV, now, scheduledDeps(slotDb(log), fetchFn, notified));
    logs.restore();
    expect(sent).toEqual(dueSlots(now).map((item) => item.slot));
    expect(sent.length).toBeGreaterThan(0);
    expect(log.filter((line) => line.startsWith("mark"))).toHaveLength(sent.length);
    expect(notified).toHaveLength(0);
    expect(logs.errors).toHaveLength(0);
  });

  it("still sends at most one GitHub warning per day", async () => {
    const log: string[] = [];
    const notified: string[] = [];
    const db = slotDb(log);
    const fetchFn = vi.fn(async () => new Response("bad credentials", { status: 401 }));
    const deps = scheduledDeps(db, fetchFn, notified);
    const logs = captureLogs();
    await runScheduled(SCHEDULED_ENV, new Date("2026-12-06T06:00:00Z"), deps);
    await runScheduled(SCHEDULED_ENV, new Date("2026-12-06T18:00:00Z"), deps);
    expect(notified).toHaveLength(1);
    await runScheduled(SCHEDULED_ENV, new Date("2026-12-07T06:00:00Z"), deps);
    logs.restore();
    expect(notified).toHaveLength(2);
    expect(notified[0]).toContain("anahtar geçersiz/süresi dolmuş");
    expect(fetchFn.mock.calls.length).toBeGreaterThanOrEqual(6);
    expect(logs.errors).toHaveLength(0);
  });

  it("does not dispatch a slot again within 30 minutes", async () => {
    const log: string[] = [];
    const notified: string[] = [];
    const now = new Date("2026-12-06T06:00:00Z");
    const clock = { now };
    const db = slotDb(log, undefined, clock);
    const fetchFn = vi.fn(async () => new Response(null, { status: 204 }));
    const deps = scheduledDeps(db, fetchFn, notified);
    const first = await runScheduled(SCHEDULED_ENV, now, deps);
    clock.now = new Date(now.getTime() + 10 * 60 * 1000);
    const second = await runScheduled(SCHEDULED_ENV, clock.now, deps);
    clock.now = new Date(now.getTime() + 31 * 60 * 1000);
    const third = await runScheduled(SCHEDULED_ENV, clock.now, deps);
    expect(first.length).toBeGreaterThan(0);
    expect(second).toEqual([]);
    expect(third).toEqual(first);
  });

  it("rethrows a database error after logging step, Postgres code and E- code", async () => {
    const failure = Object.assign(new Error("relation \"run_slots\" does not exist"), { code: "42P01" });
    const notified: string[] = [];
    const fetchFn = vi.fn(async () => new Response(null, { status: 204 }));
    const logs = captureLogs();
    const outcome = runScheduled(
      SCHEDULED_ENV,
      new Date("2026-12-06T06:00:00Z"),
      scheduledDeps(slotDb([], failure), fetchFn, notified),
    );
    await expect(outcome).rejects.toBe(failure);
    logs.restore();
    expect(fetchFn).not.toHaveBeenCalled();
    expect(notified).toHaveLength(0);
    expect(logs.errors).toHaveLength(1);
    const entry = JSON.parse(logs.errors[0]);
    expect(entry.step).toBe("scheduled.dispatch");
    expect(entry.pg_code).toBe("42P01");
    expect(entry.code).toMatch(/^E-[0-9A-Z]{6}$/);
  });

  it("keeps the slot lock when GitHub cannot be reached and fails the run", async () => {
    const log: string[] = [];
    const notified: string[] = [];
    const fetchFn = vi.fn(async () => {
      throw new TypeError("fetch failed Authorization: Bearer ghs_scheduledTokenValue1234567890");
    });
    const logs = captureLogs();
    await expect(runScheduled(
      SCHEDULED_ENV,
      new Date("2026-12-06T06:00:00Z"),
      scheduledDeps(slotDb(log), fetchFn as unknown as typeof fetch, notified),
    )).rejects.toBeInstanceOf(TypeError);
    logs.restore();
    expect(log.slice(0, 2)).toEqual([expect.stringMatching(/^state /), expect.stringMatching(/^mark /)]);
    expect(fetchFn).toHaveBeenCalledTimes(1);
    expect(notified).toHaveLength(0);
    const entry = JSON.parse(logs.errors[0]);
    expect(entry.step).toBe("scheduled.dispatch");
    expect(logs.errors.join("\n")).not.toContain("ghs_scheduledTokenValue1234567890");
  });

  it("names the database step and the notify step", async () => {
    const logs = captureLogs();
    const broken: ScheduledDeps = {
      database: () => {
        throw new Error("DATABASE_URL yok");
      },
      fetchFn: vi.fn(async () => new Response(null, { status: 204 })),
      notify: async () => undefined,
    };
    await expect(runScheduled(SCHEDULED_ENV, new Date("2026-12-06T06:00:00Z"), broken))
      .rejects.toThrow("DATABASE_URL yok");

    const telegramDown = new Error("Telegram sendMessage 502");
    const failingNotify: ScheduledDeps = {
      database: () => slotDb([]),
      fetchFn: vi.fn(async () => new Response("bad", { status: 401 })),
      notify: async () => {
        throw telegramDown;
      },
    };
    await expect(runScheduled(SCHEDULED_ENV, new Date("2026-12-06T06:00:00Z"), failingNotify))
      .rejects.toBe(telegramDown);
    logs.restore();
    const steps = logs.errors.map((line) => JSON.parse(line).step);
    expect(steps).toEqual(["scheduled.db", "scheduled.notify"]);
    expect(logs.errors.join("\n")).not.toContain(SCHEDULED_DB_PASSWORD);
    expect(logs.errors.join("\n")).not.toContain(FAKE_HOST);
  });
});


describe("MARK_DISPATCHED_SQL satır döndürmezse", () => {
  it("does not call GitHub when the slot is running or done", async () => {
    const marks: string[] = [];
    const db: Database = {
      query: async (text, values) => {
        if (text === MARK_DISPATCHED_SQL) marks.push(String(values?.[0]));
        return []; // slot yok gibi okunur ama MARK satır döndürmez (süren koşu)
      },
      transaction: async () => [],
    };
    const fetchFn = vi.fn(async () => new Response(null, { status: 204 }));
    // 27.12 pazar 20:05 TR: karne slotu vadeli.
    const sent = await runDueSlots(db, fetchFn, "token", new Date("2026-12-27T17:05:00Z"), async () => {});
    expect(marks).toContain("report 2026-12-27 20:00");
    expect(sent).toEqual([]);
    expect(fetchFn).not.toHaveBeenCalled();
  });

  it("guards a running slot for 30 minutes and still returns a row", () => {
    expect(MARK_DISPATCHED_SQL).toContain("run_slots.status <> 'done'");
    expect(MARK_DISPATCHED_SQL).toContain("run_slots.status = 'running'");
    expect(MARK_DISPATCHED_SQL).toContain("interval '30 minutes'");
    expect(MARK_DISPATCHED_SQL).toContain("COALESCE(run_slots.updated_at");
    expect(MARK_DISPATCHED_SQL).toContain("RETURNING slot_key");
  });
});
