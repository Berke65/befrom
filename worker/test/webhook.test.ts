import { neon, neonConfig } from "@neondatabase/serverless";
import { afterEach, describe, expect, it, vi } from "vitest";
import worker, { publicError, revisionIsCurrent, workerDatabaseUrl, type Env } from "../src/index";
import { EXPECTED_REVISION, UPDATING_TEXT } from "../src/revision";

const env: Env = {
  DATABASE_URL: "postgresql+psycopg://user:secret@ep.example.neon.tech/db",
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
    expect(workerDatabaseUrl("postgresql+psycopg://user:secret@host/db?sslmode=require"))
      .toBe("postgresql://user:secret@host/db?sslmode=require");
    expect(workerDatabaseUrl("  postgres://user:secret@host/db  "))
      .toBe("postgres://user:secret@host/db");
    expect(() => workerDatabaseUrl("")).toThrow("DATABASE_URL yok");
  });

  it("queries after the psycopg scheme is removed", async () => {
    neonConfig.fetchFunction = async () => new Response(
      JSON.stringify({ rows: [], fields: [] }),
      { status: 200, headers: { "content-type": "application/json" } },
    );
    const sql = neon(workerDatabaseUrl("postgresql+psycopg://u:p@ep.example.neon.tech/db"));
    await expect(sql.query("select 1")).resolves.toEqual([]);
  });

  it("removes connection strings and bot tokens from the log", () => {
    const reported = publicError(new Error(
      "Database connection string provided to neon() is not a valid URL (connection string: postgresql+psycopg://user:secret@host/db) bot123:abcTOKEN",
    ));
    expect(reported.message).not.toContain("secret");
    expect(reported.message).not.toContain("abcTOKEN");
    expect(reported.message).toContain("connection string: ***");
  });
});

describe("webhook cevabı", () => {
  it("returns 200 and tells the user when handling throws", async () => {
    const calls: { url: string; body: string }[] = [];
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      calls.push({ url: String(url), body: String(init?.body ?? "") });
      throw new Error("postgresql://user:secret@host/db down");
    });
    const logs: string[] = [];
    vi.spyOn(console, "error").mockImplementation((line: unknown) => {
      logs.push(String(line));
    });
    const response = await worker.fetch(post({ update_id: 9, message: { text: "/start", chat: { id: 1 } } }), env);
    expect(response.status).toBe(200);
    expect(logs.join("\n")).not.toContain("secret");
    expect(logs.join("\n")).toContain("postgresql://***");
    expect(calls.some((call) => call.body.includes("Bir hata oluştu"))).toBe(true);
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

function post(update: Record<string, unknown>, secret = "hook"): Request {
  return new Request("https://worker.test/", {
    method: "POST",
    headers: { "X-Telegram-Bot-Api-Secret-Token": secret, "content-type": "application/json" },
    body: JSON.stringify(update),
  });
}
