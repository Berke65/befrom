import { neon, neonConfig } from "@neondatabase/serverless";
import { afterEach, describe, expect, it, vi } from "vitest";
import worker, {
  failureText,
  publicError,
  revisionIsCurrent,
  workerDatabaseUrl,
  type Env,
} from "../src/index";
import { errorCode, pgCodeOf, redact, secretValues, stepOf, withStep } from "../src/errors";
import { callbackStep, menuStep } from "../src/handle";
import { FAKE_HOST, FAKE_PASSWORD, fakeDbUrl } from "./fake_db_url";
import { EXPECTED_REVISION, UPDATING_TEXT } from "../src/revision";

const env: Env = {
  DATABASE_URL: fakeDbUrl({ scheme: "postgresql+psycopg", user: "user", password: FAKE_PASSWORD }),
  TELEGRAM_TOKEN: "123:abc",
  TELEGRAM_CHAT_ID: "1",
  TELEGRAM_WEBHOOK_SECRET: "hook",
};

afterEach(() => {
  neonConfig.fetchFunction = undefined;
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("veritabanı adresi ve hata kaydı", () => {
  it("turns the Python driver scheme into a plain postgres URL", () => {
    const auth = { user: "user", password: FAKE_PASSWORD, path: "/db?sslmode=require" };
    expect(workerDatabaseUrl(fakeDbUrl({ ...auth, scheme: "postgresql+psycopg" })))
      .toBe(fakeDbUrl({ ...auth, scheme: "postgresql" }));
    const plain = fakeDbUrl({ scheme: "postgres", user: "user", password: FAKE_PASSWORD });
    expect(workerDatabaseUrl(`  ${plain}  `)).toBe(plain);
    expect(() => workerDatabaseUrl("")).toThrow("DATABASE_URL yok");
  });

  it("queries after the psycopg scheme is removed", async () => {
    neonConfig.fetchFunction = async () => new Response(
      JSON.stringify({ rows: [], fields: [] }),
      { status: 200, headers: { "content-type": "application/json" } },
    );
    const sql = neon(workerDatabaseUrl(fakeDbUrl({ scheme: "postgresql+psycopg", user: "u", password: "p" })));
    await expect(sql.query("select 1")).resolves.toEqual([]);
  });

  it("removes connection strings and bot tokens from the log", () => {
    const reported = publicError(new Error(
      `Database connection string provided to neon() is not a valid URL (connection string: ${fakeDbUrl({ scheme: "postgresql+psycopg", user: "user", password: FAKE_PASSWORD })}) bot123:abcTOKEN`,
    ));
    expect(reported.message).not.toContain(FAKE_PASSWORD);
    expect(reported.message).not.toContain(FAKE_HOST);
    expect(reported.message).not.toContain("abcTOKEN");
    expect(reported.message).toContain("connection string: ***");
  });
});

describe("webhook cevabı", () => {
  it("returns 200 and tells the user when handling throws", async () => {
    const calls: { url: string; body: string }[] = [];
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      calls.push({ url: String(url), body: String(init?.body ?? "") });
      throw new Error(`${fakeDbUrl({ user: "user", password: FAKE_PASSWORD })} down`);
    });
    const logs: string[] = [];
    vi.spyOn(console, "error").mockImplementation((line: unknown) => {
      logs.push(String(line));
    });
    const response = await worker.fetch(post({ update_id: 9, message: { text: "/start", chat: { id: 1 } } }), env);
    expect(response.status).toBe(200);
    expect(logs.join("\n")).not.toContain(FAKE_PASSWORD);
    expect(logs.join("\n")).toContain(["postgresql", "://***"].join(""));
    expect(calls.some((call) => call.body.includes("Bir hata oluştu"))).toBe(true);
  });

  it("logs step, Postgres code and the same E- code the user sees", async () => {
    neonConfig.fetchFunction = async () => new Response(
      JSON.stringify({ message: 'relation "alembic_version" does not exist', code: "42P01" }),
      { status: 400, headers: { "content-type": "application/json" } },
    );
    const calls: { url: string; body: string }[] = [];
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      calls.push({ url: String(url), body: String(init?.body ?? "") });
      return new Response("{}", { status: 200 });
    });
    const logs: string[] = [];
    vi.spyOn(console, "error").mockImplementation((line: unknown) => {
      logs.push(String(line));
    });
    const response = await worker.fetch(post({ update_id: 11, message: { text: "/start", chat: { id: 1 } } }), env);
    expect(response.status).toBe(200);
    expect(logs).toHaveLength(1);
    const entry = JSON.parse(logs[0]);
    expect(entry.step).toBe("webhook.revision");
    expect(entry.pg_code).toBe("42P01");
    expect(entry.update_id).toBe(11);
    expect(entry.message).toContain("alembic_version");
    expect(entry.code).toMatch(/^E-[0-9A-Z]{6}$/);
    expect(typeof entry.stack).toBe("string");
    const sent = calls.find((call) => call.url.endsWith("/sendMessage"));
    expect(JSON.parse(sent?.body ?? "{}").text).toBe(`Bir hata oluştu (kod: ${entry.code})`);
  });

  it("names the handler step when a menu action fails", async () => {
    let queries = 0;
    neonConfig.fetchFunction = async () => {
      queries += 1;
      if (queries === 1) {
        return new Response(
          JSON.stringify({ fields: [{ name: "version_num", dataTypeID: 25 }], rows: [[EXPECTED_REVISION]] }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      }
      return new Response(
        JSON.stringify({ message: "deadlock detected", code: "40P01" }),
        { status: 400, headers: { "content-type": "application/json" } },
      );
    };
    vi.stubGlobal("fetch", async () => new Response("{}", { status: 200 }));
    const logs: string[] = [];
    vi.spyOn(console, "error").mockImplementation((line: unknown) => {
      logs.push(String(line));
    });
    await worker.fetch(post({ update_id: 12, message: { text: "📊 Portföyüm", chat: { id: 1 } } }), env);
    const entry = JSON.parse(logs[0]);
    expect(entry.step).toBe("menu.portfolio");
    expect(entry.pg_code).toBe("40P01");
  });

  it("logs a failed failure notice with the same code", async () => {
    vi.stubGlobal("fetch", async () => {
      throw new Error("network down for bot123:abcTOKEN");
    });
    const logs: string[] = [];
    vi.spyOn(console, "error").mockImplementation((line: unknown) => {
      logs.push(String(line));
    });
    const response = await worker.fetch(post({ update_id: 13, message: { text: "/start", chat: { id: 1 } } }), env);
    expect(response.status).toBe(200);
    const entries = logs.map((line) => JSON.parse(line));
    expect(entries.map((entry) => entry.step)).toEqual(["webhook.revision", "webhook.notify_failure"]);
    expect(entries[1].code).toBe(entries[0].code);
    expect(logs.join("\n")).not.toContain("abcTOKEN");
  });

  it("answers a callback and stays on 200 while the schema revision differs", async () => {
    neonConfig.fetchFunction = async () => new Response(
      JSON.stringify({
        fields: [{ name: "version_num", dataTypeID: 25 }],
        rows: [["0004_portfolio"]],
      }),
      { status: 200, headers: { "content-type": "application/json" } },
    );
    const calls: { url: string; body: string }[] = [];
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      calls.push({ url: String(url), body: String(init?.body ?? "") });
      return new Response("{}", { status: 200 });
    });
    const update = {
      update_id: 4,
      callback_query: {
        id: "cb-1",
        data: "m:buy",
        message: { chat: { id: 1 } },
      },
    };
    const response = await worker.fetch(post(update), env);
    expect(response.status).toBe(200);
    expect(revisionIsCurrent([{ version_num: EXPECTED_REVISION }], EXPECTED_REVISION)).toBe(true);
    expect(revisionIsCurrent([{ version_num: "0004_portfolio" }], EXPECTED_REVISION)).toBe(false);
    const urls = calls.map((call) => call.url).join("\n");
    const bodies = calls.map((call) => call.body).join("\n");
    expect(urls).toContain("answerCallbackQuery");
    expect(urls).toContain("sendMessage");
    expect(bodies).toContain(UPDATING_TEXT);
  });

  it("rejects a request whose webhook secret does not match", async () => {
    const response = await worker.fetch(post({ update_id: 1 }, "other"), env);
    expect(response.status).toBe(401);
  });
});

describe("hata kodu, adım ve maskeleme", () => {
  it("makes E- codes from six symbols", () => {
    expect(errorCode((bytes) => bytes.set([0, 1, 9, 10, 33, 34]))).toBe("E-019AZ0");
    expect(errorCode()).toMatch(/^E-[0-9A-HJ-NP-Z]{6}$/);
    expect(failureText("E-ABC123")).toBe("Bir hata oluştu (kod: E-ABC123)");
  });

  it("keeps the innermost step and rethrows the same error", async () => {
    const original = new Error("boom");
    const caught = await withStep("outer", () => withStep("inner", async () => {
      throw original;
    })).catch((error: unknown) => error);
    expect(caught).toBe(original);
    expect(stepOf(caught)).toBe("inner");
    const wrapped = await withStep("only", async () => {
      throw "plain";
    }).catch((error: unknown) => error);
    expect(wrapped).toBeInstanceOf(Error);
    expect(stepOf(wrapped)).toBe("only");
  });

  it("finds the SQLSTATE on the error or its cause", () => {
    expect(pgCodeOf(Object.assign(new Error("x"), { code: "23505" }))).toBe("23505");
    expect(pgCodeOf(new Error("x", { cause: Object.assign(new Error("y"), { code: "42P01" }) }))).toBe("42P01");
    expect(pgCodeOf(Object.assign(new Error("x"), { code: "ECONNRESET" }))).toBeNull();
    expect(pgCodeOf("text")).toBeNull();
  });

  it("names steps from callbacks and menu buttons", () => {
    expect(callbackStep("d:42:b")).toBe("decision.buy");
    expect(callbackStep("d:42:y")).toBe("decision.buy");
    expect(callbackStep("d:42:f")).toBe("decision.different");
    expect(callbackStep("d:42:s")).toBe("decision.skip");
    expect(callbackStep("d:42:u")).toBe("decision.undo");
    expect(callbackStep("d:42:l")).toBe("decision.late");
    expect(callbackStep("c:42:y")).toBe("decision.confirm");
    expect(callbackStep("c:0:y")).toBe("trade.confirm");
    expect(callbackStep("s:3")).toBe("trade.sell_start");
    expect(callbackStep("k:7")).toBe("menu.detail");
    expect(callbackStep("m:in")).toBe("trade.manual");
    expect(callbackStep("t:today")).toBe("trade.today");
    expect(callbackStep("zz")).toBe("callback.unknown");
    expect(menuStep("📊 Portföyüm")).toBe("menu.portfolio");
    expect(menuStep("👻 Kaçırdıklarım")).toBe("menu.missed");
    expect(menuStep("📈 Karne")).toBe("menu.report");
    expect(menuStep("➕ İşlem ekle")).toBe("menu.add");
  });

  it("never lets a secret, token or connection address into the log", () => {
    const dbPassword = ["s3cret", "Pass"].join("");
    const otherPassword = ["pw", "1234"].join("");
    const secrets = secretValues([
      fakeDbUrl({ scheme: "postgresql+psycopg", user: "user", password: dbPassword }),
      "123:abcTOKEN",
      "hook-secret-value",
      "ghp_abcdefghijklmnopqrstuvwxyz0123",
      undefined,
    ]);
    const text = [
      `url ${fakeDbUrl({ user: "user", password: dbPassword })}`,
      `pw ${dbPassword} alone`,
      "tg https://api.telegram.org/bot123:abcTOKEN/sendMessage",
      "hook hook-secret-value",
      "gh ghp_abcdefghijklmnopqrstuvwxyz0123 and github_pat_11ABCDEFG0123456789_abcdefghij",
      "auth Bearer someOtherToken123",
      ["https://", "name:", otherPassword, "@", ["example", "com"].join("."), "/x"].join(""),
    ].join("\n");
    const hidden = redact(text, secrets);
    for (const leak of [
      dbPassword,
      "abcTOKEN",
      "hook-secret-value",
      "ghp_abc",
      "github_pat_11",
      "someOtherToken123",
      otherPassword,
      FAKE_HOST,
    ]) {
      expect(hidden).not.toContain(leak);
    }
    expect(publicError(new Error(text), secrets).message).not.toContain(dbPassword);
  });

});

function post(update: Record<string, unknown>, secret = "hook"): Request {
  return new Request("https://worker.test/", {
    method: "POST",
    headers: { "X-Telegram-Bot-Api-Secret-Token": secret, "content-type": "application/json" },
    body: JSON.stringify(update),
  });
}
