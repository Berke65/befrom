import { neon, type NeonQueryFunction } from "@neondatabase/serverless";
import { handleUpdate, type Database } from "./handle";
import { AUTH_WARNING_TEXT, runDueSlots } from "./dispatch";
import { EXPECTED_REVISION, UPDATING_TEXT } from "./revision";

export interface Env {
  DATABASE_URL: string;
  TELEGRAM_TOKEN: string;
  TELEGRAM_CHAT_ID: string;
  TELEGRAM_WEBHOOK_SECRET: string;
  GITHUB_DISPATCH_TOKEN?: string;
}

const FAILURE_TEXT = "Bir hata oluştu";

export function workerDatabaseUrl(url: string | undefined): string {
  const trimmed = (url ?? "").trim();
  if (!trimmed) throw new Error("DATABASE_URL yok");
  const normalized = trimmed.replace(/^postgres(?:ql)?\+psycopg:\/\//i, "postgresql://");
  if (!/^postgres(?:ql)?:\/\//i.test(normalized)) {
    throw new Error("DATABASE_URL şeması postgresql değil");
  }
  return normalized;
}

export function publicError(error: unknown): { message: string; stack?: string } {
  const message = error instanceof Error ? error.message : String(error);
  const stack = error instanceof Error ? error.stack : undefined;
  return {
    message: redact(message),
    stack: stack ? redact(stack) : undefined,
  };
}

export default {
  async scheduled(_event: ScheduledController, env: Env, ctx: ExecutionContext): Promise<void> {
    ctx.waitUntil(dispatchScheduled(env, new Date()));
  },

  async fetch(request: Request, env: Env): Promise<Response> {
    if (request.method !== "POST") return new Response("ok");
    let update: Record<string, unknown> = {};
    try {
      const secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token");
      if (!secret || secret !== (env.TELEGRAM_WEBHOOK_SECRET ?? "").trim()) {
        return new Response("unauthorized", { status: 401 });
      }
      update = (await request.json()) as Record<string, unknown>;
      const token = (env.TELEGRAM_TOKEN ?? "").trim();
      const db = neonDatabase(neon(workerDatabaseUrl(env.DATABASE_URL)));
      const revisions = await db.query("SELECT version_num FROM alembic_version");
      if (!revisionIsCurrent(revisions, EXPECTED_REVISION)) {
        await tellUpdating(token, env, update);
        return new Response("ok");
      }
      await handleUpdate(update, {
        db,
        chatId: (env.TELEGRAM_CHAT_ID ?? "").trim(),
        now: new Date(),
        telegram: (method, body) => callTelegram(token, method, body),
      });
    } catch (error) {
      const reported = publicError(error);
      console.error(JSON.stringify({
        update_id: update.update_id ?? null,
        message: reported.message,
        stack: reported.stack,
      }));
      await notifyFailure(env, update);
      return new Response("ok");
    }
    return new Response("ok");
  },
};

export function revisionIsCurrent(rows: unknown, expected: string): boolean {
  if (!Array.isArray(rows) || rows.length !== 1) return false;
  const row = rows[0];
  if (!row || typeof row !== "object" || !("version_num" in row)) return false;
  return (row as { version_num?: unknown }).version_num === expected;
}

export function neonDatabase(sql: NeonQueryFunction<false, false>): Database {
  return {
    query: (text, values) => sql.query(text, values),
    transaction: async (queries) => {
      const results = await sql.transaction((txn) =>
        queries.map((query) => txn.query(query.text, query.values)),
      );
      return (results[results.length - 1] ?? []) as Record<string, unknown>[];
    },
  };
}

async function callTelegram(
  token: string,
  method: string,
  body: Record<string, unknown>,
): Promise<void> {
  const response = await fetch(`https://api.telegram.org/bot${token}/${method}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  if (response.ok) return;
  let description = "";
  try {
    const payload = await response.json() as { description?: string };
    description = payload.description ?? "";
  } catch {
    description = "";
  }
  throw new Error(`Telegram ${method} ${response.status} ${description}`.trim());
}

async function dispatchScheduled(env: Env, now: Date): Promise<void> {
  const token = (env.GITHUB_DISPATCH_TOKEN ?? "").trim();
  if (!token) {
    console.error(JSON.stringify({ message: "GITHUB_DISPATCH_TOKEN yok" }));
    return;
  }
  const db = neonDatabase(neon(workerDatabaseUrl(env.DATABASE_URL)));
  await runDueSlots(db, fetch, token, now, async () => {
    const chat = (env.TELEGRAM_CHAT_ID ?? "").trim();
    const telegram = (env.TELEGRAM_TOKEN ?? "").trim();
    if (!chat || !telegram) return;
    await callTelegram(telegram, "sendMessage", { chat_id: chat, text: AUTH_WARNING_TEXT });
  });
}

async function tellUpdating(
  token: string,
  env: Env,
  update: Record<string, unknown>,
): Promise<void> {
  try {
    const callback = update.callback_query as Record<string, unknown> | undefined;
    if (token && callback && callback.id !== undefined) {
      await callTelegram(token, "answerCallbackQuery", {
        callback_query_id: callback.id,
        text: UPDATING_TEXT,
      });
    }
    const expected = (env.TELEGRAM_CHAT_ID ?? "").trim();
    const chat = chatIdOf(update);
    if (!token || chat === null || String(chat) !== expected) return;
    await callTelegram(token, "sendMessage", {
      chat_id: chat,
      text: UPDATING_TEXT,
    });
  } catch (error) {
    console.error(JSON.stringify(publicError(error)));
  }
}

async function notifyFailure(env: Env, update: Record<string, unknown>): Promise<void> {
  try {
    const token = (env.TELEGRAM_TOKEN ?? "").trim();
    const expected = (env.TELEGRAM_CHAT_ID ?? "").trim();
    const chat = chatIdOf(update);
    if (!token || chat === null || String(chat) !== expected) return;
    await fetch(`https://api.telegram.org/bot${token}/sendMessage`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ chat_id: chat, text: FAILURE_TEXT }),
    });
  } catch {
    // Webhook yine 200 döner; Telegram aynı update'i tekrar göndermesin.
  }
}

function chatIdOf(update: Record<string, unknown>): number | null {
  const callback = update.callback_query as Record<string, unknown> | undefined;
  const message = (callback?.message ?? update.message) as Record<string, unknown> | undefined;
  const chat = message?.chat as Record<string, unknown> | undefined;
  return typeof chat?.id === "number" ? chat.id : null;
}

function redact(text: string): string {
  return text
    .replace(/\(connection string:[^)]*\)/gi, "(connection string: ***)")
    .replace(/postgres(?:ql)?(?:\+[a-z0-9]+)?:\/\/\S+/gi, "postgresql://***")
    .replace(/bot\d+:[A-Za-z0-9_-]+/g, "bot***");
}
