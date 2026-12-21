/** Tek cron her 15 dakikada uyanır. Hangi işin vakti geldiği bu tablodadır. */

export interface ScheduleEntry {
  job: "bist" | "crypto" | "evaluate" | "backup" | "report";
  days: "daily" | "weekdays" | "sunday";
  time: string;
  lastAttempt: string;
}

export const SCHEDULE: ScheduleEntry[] = [
  { job: "crypto", days: "daily", time: "09:00", lastAttempt: "10:00" },
  { job: "crypto", days: "daily", time: "21:00", lastAttempt: "22:00" },
  { job: "bist", days: "weekdays", time: "18:30", lastAttempt: "21:00" },
  { job: "evaluate", days: "daily", time: "19:00", lastAttempt: "20:00" },
  { job: "backup", days: "sunday", time: "04:00", lastAttempt: "07:00" },
  { job: "report", days: "sunday", time: "20:00", lastAttempt: "21:00" },
];

export interface DueSlot {
  job: ScheduleEntry["job"];
  slot: string;
  final: boolean;
}

export interface SlotState {
  status: string;
  dispatchedAt: string | Date | null;
}

const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

export function istanbulParts(now: Date): { date: string; minutes: number; weekday: number } {
  const formatted = new Intl.DateTimeFormat("en-US", {
    timeZone: "Europe/Istanbul",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    weekday: "short",
    hourCycle: "h23",
  }).formatToParts(now);
  const parts = Object.fromEntries(formatted.map((part) => [part.type, part.value]));
  const hour = parts.hour === "24" ? 0 : Number(parts.hour);
  return {
    date: `${parts.year}-${parts.month}-${parts.day}`,
    minutes: hour * 60 + Number(parts.minute),
    weekday: WEEKDAYS.indexOf(parts.weekday),
  };
}

function minutesOf(clock: string): number {
  const [hour, minute] = clock.split(":").map(Number);
  return hour * 60 + minute;
}

export function dueSlots(now: Date, entries: ScheduleEntry[] = SCHEDULE): DueSlot[] {
  const local = istanbulParts(now);
  const due: DueSlot[] = [];
  for (const entry of entries) {
    if (entry.days === "weekdays" && (local.weekday === 0 || local.weekday === 6)) continue;
    if (entry.days === "sunday" && local.weekday !== 0) continue;
    const start = minutesOf(entry.time);
    const end = minutesOf(entry.lastAttempt);
    if (local.minutes < start || local.minutes > end) continue;
    due.push({
      job: entry.job,
      slot: `${entry.job} ${local.date} ${entry.time}`,
      final: local.minutes >= end,
    });
  }
  return due;
}

export function shouldDispatch(row: SlotState | null, now: Date, final: boolean): boolean {
  if (!row) return true;
  if (row.status === "done") return false;
  const elapsed = elapsedMs(row.dispatchedAt, now);
  if (row.status === "waiting") {
    if (final) return true;
    return elapsed >= 60 * 60 * 1000;
  }
  return elapsed >= 30 * 60 * 1000;
}

export function shouldWarnAuth(status: number): boolean {
  return status === 401 || status === 403 || status === 404 || status === 422;
}

export function authWarningSlot(now: Date): string {
  return `github-auth ${istanbulParts(now).date}`;
}

function elapsedMs(dispatchedAt: string | Date | null, now: Date): number {
  if (!dispatchedAt) return Number.POSITIVE_INFINITY;
  const ms = dispatchedAt instanceof Date ? dispatchedAt.getTime() : Date.parse(dispatchedAt);
  if (Number.isNaN(ms)) return Number.POSITIVE_INFINITY;
  return now.getTime() - ms;
}
