import type { Database } from "./handle";
import {
  authWarningSlot,
  dueSlots,
  shouldDispatch,
  shouldWarnAuth,
  type DueSlot,
  type SlotState,
} from "./schedule";

const REPO = "Berke65/befrom";
const WORKFLOW = "scan.yml";

const MARK_DISPATCHED = `
INSERT INTO run_slots (slot_key, status, dispatched_at, updated_at)
VALUES ($1, 'dispatched', now(), now())
ON CONFLICT (slot_key) DO UPDATE
SET status = 'dispatched', dispatched_at = now(), updated_at = now()
WHERE run_slots.status <> 'done'
`;

const CLAIM_AUTH_WARNING = `
INSERT INTO run_slots (slot_key, status, dispatched_at, updated_at)
VALUES ($1, 'done', now(), now())
ON CONFLICT (slot_key) DO NOTHING
RETURNING slot_key
`;

export const AUTH_WARNING_TEXT = "GitHub tetikleme anahtarının süresi dolmuş veya yetkisi yok.";

export async function dispatchWorkflow(
  fetchFn: typeof fetch,
  token: string,
  item: DueSlot,
): Promise<number> {
  const response = await fetchFn(
    `https://api.github.com/repos/${REPO}/actions/workflows/${WORKFLOW}/dispatches`,
    {
      method: "POST",
      headers: {
        authorization: `Bearer ${token}`,
        accept: "application/vnd.github+json",
        "content-type": "application/json",
        "x-github-api-version": "2022-11-28",
      },
      body: JSON.stringify({
        ref: "main",
        inputs: { mode: item.job, slot: item.slot },
      }),
    },
  );
  return response.status;
}

export async function dispatchOnceWithRetry(
  fetchFn: typeof fetch,
  token: string,
  item: DueSlot,
): Promise<number> {
  const first = await dispatchWorkflow(fetchFn, token, item);
  if (first >= 200 && first < 300) return first;
  console.error(JSON.stringify({ slot: item.slot, status: first, retry: true }));
  return dispatchWorkflow(fetchFn, token, item);
}

export async function runDueSlots(
  db: Database,
  fetchFn: typeof fetch,
  token: string,
  now: Date,
  notifyAuth: () => Promise<void>,
): Promise<string[]> {
  const sent: string[] = [];
  let authFailed = false;
  for (const item of dueSlots(now)) {
    const rows = await db.query(
      "SELECT status, dispatched_at FROM run_slots WHERE slot_key = $1",
      [item.slot],
    );
    if (!shouldDispatch(slotState(rows), now, item.final)) continue;
    await db.query(MARK_DISPATCHED, [item.slot]);
    const status = await dispatchOnceWithRetry(fetchFn, token, item);
    sent.push(item.slot);
    if (shouldWarnAuth(status)) authFailed = true;
  }
  if (authFailed && await claimAuthWarning(db, now)) {
    await notifyAuth();
  }
  return sent;
}

export async function claimAuthWarning(db: Database, now: Date): Promise<boolean> {
  const rows = await db.query(CLAIM_AUTH_WARNING, [authWarningSlot(now)]);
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
