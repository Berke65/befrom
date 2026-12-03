import { neon, type NeonQueryFunction } from "@neondatabase/serverless";
import { handleUpdate, type Database } from "./handle";

export interface Env {
  DATABASE_URL: string;
  TELEGRAM_TOKEN: string;
  TELEGRAM_CHAT_ID: string;
  TELEGRAM_WEBHOOK_SECRET: string;
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    if (request.method !== "POST") return new Response("ok");
    const secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token");
    if (!secret || secret !== env.TELEGRAM_WEBHOOK_SECRET) {
      return new Response("unauthorized", { status: 401 });
    }
    const update = (await request.json()) as Record<string, unknown>;
    try {
      await handleUpdate(update, {
        db: neonDatabase(neon(env.DATABASE_URL)),
        chatId: env.TELEGRAM_CHAT_ID,
        now: new Date(),
        telegram: (method, body) => callTelegram(env.TELEGRAM_TOKEN, method, body),
      });
    } catch {
      return new Response("error", { status: 500 });
    }
    return new Response("ok");
  },
};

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
  await fetch(`https://api.telegram.org/bot${token}/${method}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
}
