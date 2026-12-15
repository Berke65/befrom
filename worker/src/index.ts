import { neon, type NeonQueryFunction } from "@neondatabase/serverless";
import { handleUpdate, type Database } from "./handle";
import { startDispatch } from "./dispatch";
import { errorCode, logError, secretValues, stepOf, withStep } from "./errors";
import { EXPECTED_REVISION, UPDATING_TEXT } from "./revision";
import { REVISION_SQL } from "./sql";

export interface Env {
  DATABASE_URL: string;
  TELEGRAM_TOKEN: string;
  TELEGRAM_CHAT_ID: string;
  TELEGRAM_WEBHOOK_SECRET: string;
  GITHUB_DISPATCH_TOKEN?: string;
}

export { publicError } from "./errors";

export function failureText(code: string): string {
  return `Bir hata oluştu (kod: ${code})`;
}

export function envSecrets(env: Env): string[] {
  return secretValues([
    env.DATABASE_URL,
    env.TELEGRAM_TOKEN,
    env.TELEGRAM_WEBHOOK_SECRET,
    env.GITHUB_DISPATCH_TOKEN,
  ]);
}

export function workerDatabaseUrl(url: string | undefined): string {
  const trimmed = (url ?? "").trim();
  if (!trimmed) throw new Error("DATABASE_URL yok");
  const normalized = trimmed.replace(/^postgres(?:ql)?\+psycopg:\/\//i, "postgresql://");
  if (!/^postgres(?:ql)?:\/\//i.test(normalized)) {
    throw new Error("DATABASE_URL şeması postgresql değil");
  }
  return normalized;
}

export default {
  async scheduled(_event: ScheduledController, env: Env, ctx: ExecutionContext): Promise<void> {
    ctx.waitUntil(runScheduled(env, new Date()));
  },

  async fetch(request: Request, env: Env): Promise<Response> {
    if (request.method !== "POST") return new Response("ok");
    let update: Record<string, unknown> = {};
    try {
      const secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token");
      if (!secret || secret !== (env.TELEGRAM_WEBHOOK_SECRET ?? "").trim()) {
        return new Response("unauthorized", { status: 401 });
      }
      update = await withStep(
        "webhook.parse",
        async () => (await request.json()) as Record<string, unknown>,
      );
      const token = (env.TELEGRAM_TOKEN ?? "").trim();
      const db = await withStep(
        "webhook.db",
        async () => neonDatabase(neon(workerDatabaseUrl(env.DATABASE_URL))),
      );
      const revisions = await withStep("webhook.revision", () => db.query(REVISION_SQL));
      if (!revisionIsCurrent(revisions, EXPECTED_REVISION)) {
        await tellUpdating(token, env, update);
        return new Response("ok");
      }
      await withStep("webhook.handle", () => handleUpdate(update, {
        db,
        chatId: (env.TELEGRAM_CHAT_ID ?? "").trim(),
        now: new Date(),
        telegram: (method, body) => callTelegram(token, method, body),
      }));
    } catch (error) {
      const code = errorCode();
      logError({
        code,
        step: stepOf(error) ?? "webhook",
        error,
        updateId: update.update_id,
        secrets: envSecrets(env),
      });
      await notifyFailure(env, update, code);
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

export interface ScheduledDeps {
  database(env: Env): Database;
  fetchFn: typeof fetch;
  notify(env: Env, text: string): Promise<void>;
}

const LIVE_SCHEDULED: ScheduledDeps = {
  database: (env) => neonDatabase(neon(workerDatabaseUrl(env.DATABASE_URL))),
  fetchFn: (input, init) => fetch(input, init),
  notify: async (env, text) => {
    const chat = (env.TELEGRAM_CHAT_ID ?? "").trim();
    const telegram = (env.TELEGRAM_TOKEN ?? "").trim();
    if (!chat || !telegram) return;
    await callTelegram(telegram, "sendMessage", { chat_id: chat, text });
  },
};

/**
 * Zamanlanmış dispatch. startDispatch'in davranışı aynen korunur; hata yalnızca
 * adım adı ve kodla loglanır ve aynen yeniden fırlatılır (başarılı sayılmaz).
 */
export async function runScheduled(
  env: Env,
  now: Date,
  deps: ScheduledDeps = LIVE_SCHEDULED,
): Promise<string[]> {
  try {
    const db = await withStep("scheduled.db", async () => deps.database(env));
    return await withStep("scheduled.dispatch", () => startDispatch(
      db,
      deps.fetchFn,
      env.GITHUB_DISPATCH_TOKEN,
      now,
      (text) => withStep("scheduled.notify", () => deps.notify(env, text)),
    ));
  } catch (error) {
    logError({
      code: errorCode(),
      step: stepOf(error) ?? "scheduled",
      error,
      secrets: envSecrets(env),
    });
    throw error;
  }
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
    logError({
      code: errorCode(),
      step: "webhook.updating_notice",
      error,
      updateId: update.update_id,
      secrets: envSecrets(env),
    });
  }
}

async function notifyFailure(
  env: Env,
  update: Record<string, unknown>,
  code: string,
): Promise<void> {
  try {
    const token = (env.TELEGRAM_TOKEN ?? "").trim();
    const expected = (env.TELEGRAM_CHAT_ID ?? "").trim();
    const chat = chatIdOf(update);
    if (!token || chat === null || String(chat) !== expected) return;
    await fetch(`https://api.telegram.org/bot${token}/sendMessage`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ chat_id: chat, text: failureText(code) }),
    });
  } catch (error) {
    // Webhook yine 200 döner; Telegram aynı update'i tekrar göndermesin.
    logError({
      code,
      step: "webhook.notify_failure",
      error,
      updateId: update.update_id,
      secrets: envSecrets(env),
    });
  }
}

function chatIdOf(update: Record<string, unknown>): number | null {
  const callback = update.callback_query as Record<string, unknown> | undefined;
  const message = (callback?.message ?? update.message) as Record<string, unknown> | undefined;
  const chat = message?.chat as Record<string, unknown> | undefined;
  return typeof chat?.id === "number" ? chat.id : null;
}
