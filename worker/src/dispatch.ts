import type { Database } from "./handle";
import {
  authWarningSlot,
  dueSlots,
  shouldDispatch,
  shouldWarnAuth,
  type DueSlot,
  type SlotState,
} from "./schedule";

import {
  CLAIM_AUTH_WARNING_SQL,
  MARK_DISPATCHED_SQL,
  SLOT_STATE_SQL,
} from "./sql";

const REPO = "Berke65/befrom";
const SCAN_WORKFLOW = "scan.yml";
const BACKUP_WORKFLOW = "backup.yml";

/** Yedek ayrı workflow'dur ve yalnız slot input'u alır; fazla input 422 döner. */
export function dispatchTarget(item: DueSlot): { workflow: string; inputs: Record<string, string> } {
  if (item.job === "backup") {
    return { workflow: BACKUP_WORKFLOW, inputs: { slot: item.slot } };
  }
  return { workflow: SCAN_WORKFLOW, inputs: { mode: item.job, slot: item.slot } };
}

export const MISSING_TOKEN_TEXT = "Worker'da GitHub anahtarı tanımlı değil";

const GITHUB_STATUS_TEXT: Record<number, string> = {
  401: "anahtar geçersiz/süresi dolmuş",
  403: "erişim reddedildi (yetki veya istek başlığı)",
  404: "workflow veya repo bulunamadı",
  422: "workflow input'u uyuşmuyor",
};

export function clipGithubBody(body: string, token: string): string {
  const hidden = token ? body.split(token).join("***") : body;
  return hidden.slice(0, 200);
}

export function githubFailureText(status: number, body: string, token = ""): string | null {
  const reason = GITHUB_STATUS_TEXT[status];
  if (!reason) return null;
  const snippet = clipGithubBody(body, token);
  return snippet ? `GitHub ${status}: ${reason}\n${snippet}` : `GitHub ${status}: ${reason}`;
}

export function dispatchHeaders(token: string): Record<string, string> {
  return {
    "User-Agent": "befrom-worker",
    Accept: "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    Authorization: `Bearer ${token}`,
    "Content-Type": "application/json",
  };
}

export async function dispatchWorkflow(
  fetchFn: typeof fetch,
  token: string,
  item: DueSlot,
): Promise<{ status: number; body: string }> {
  const target = dispatchTarget(item);
  const response = await fetchFn(
    `https://api.github.com/repos/${REPO}/actions/workflows/${target.workflow}/dispatches`,
    {
      method: "POST",
      headers: dispatchHeaders(token),
      body: JSON.stringify({ ref: "main", inputs: target.inputs }),
    },
  );
  return { status: response.status, body: clipGithubBody(await response.text(), token) };
}

export async function dispatchOnceWithRetry(
  fetchFn: typeof fetch,
  token: string,
  item: DueSlot,
): Promise<{ status: number; body: string }> {
  const first = await dispatchWorkflow(fetchFn, token, item);
  if (first.status >= 200 && first.status < 300) return first;
  console.log(githubFailureText(first.status, first.body, token) ?? `GitHub ${first.status}\n${first.body}`);
  const second = await dispatchWorkflow(fetchFn, token, item);
  if (second.status < 200 || second.status >= 300) {
    console.log(githubFailureText(second.status, second.body, token) ?? `GitHub ${second.status}\n${second.body}`);
  }
  return second;
}

export async function startDispatch(
  db: Database,
  fetchFn: typeof fetch,
  token: string | undefined,
  now: Date,
  notify: (text: string) => Promise<void>,
): Promise<string[]> {
  const trimmed = (token ?? "").trim();
  if (!trimmed) {
    console.log(MISSING_TOKEN_TEXT);
    if (await claimAuthWarning(db, now)) await notify(MISSING_TOKEN_TEXT);
    return [];
  }
  return runDueSlots(db, fetchFn, trimmed, now, notify);
}

export async function runDueSlots(
  db: Database,
  fetchFn: typeof fetch,
  token: string,
  now: Date,
  notify: (text: string) => Promise<void>,
): Promise<string[]> {
  const sent: string[] = [];
  let warning: string | null = null;
  for (const item of dueSlots(now)) {
    const rows = await db.query(SLOT_STATE_SQL, [item.slot]);
    if (!shouldDispatch(slotState(rows), now, item.final)) continue;
    const marked = await db.query(MARK_DISPATCHED_SQL, [item.slot]);
    if (marked.length === 0) continue; // süren koşu ya da bitmiş slot: tetikleme yok
    const result = await dispatchOnceWithRetry(fetchFn, token, item);
    sent.push(item.slot);
    const text = githubFailureText(result.status, result.body, token);
    if (text && shouldWarnAuth(result.status)) warning = text;
  }
  if (warning && await claimAuthWarning(db, now)) {
    await notify(warning);
  }
  return sent;
}

export async function claimAuthWarning(db: Database, now: Date): Promise<boolean> {
  const rows = await db.query(CLAIM_AUTH_WARNING_SQL, [authWarningSlot(now)]);
  return rows.length > 0;
}

function slotState(rows: Record<string, unknown>[]): SlotState | null {
  const row = rows[0];
  if (!row) return null;
  const dispatched = row.dispatched_at;
  return {
    status: String(row.status ?? ""),
    dispatchedAt: typeof dispatched === "string" || dispatched instanceof Date ? dispatched : null,
  };
}
