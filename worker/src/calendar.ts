/**
 * Son kapanışın tarihi ve bayatlığı (Europe/Istanbul).
 *
 * Hisse ve gümüş: BIST seans günleri (hafta sonu ve Türkiye resmi tatilleri
 * kapalı). Kural Python'daki src/validation/calendar.py ile aynıdır: seans
 * gününde 18:10'dan önce beklenen son kapanış önceki seanstır.
 * Kripto: günlük mum UTC gününe göre; beklenen son kapanmış mum dünkü UTC mumu.
 *
 * TR_HOLIDAYS, Python'un kullandığı holidays.country_holidays("TR") listesinin
 * kopyasıdır; tests/test_worker_calendar.py ikisini karşılaştırır. Kapsam
 * HOLIDAYS_COVER_UNTIL'e kadardır; sonrasında yalnız hafta sonu kapalı sayılır
 * (bayramda gecikme fazla sayılabilir, eksik sayılmaz).
 */

export const TR_HOLIDAYS: readonly string[] = [
  "2026-01-01", "2026-03-20", "2026-03-21", "2026-03-22", "2026-04-23",
  "2026-05-01", "2026-05-19", "2026-05-27", "2026-05-28", "2026-05-29",
  "2026-05-30", "2026-07-15", "2026-08-30", "2026-10-29",
  "2027-01-01", "2027-03-09", "2027-03-10", "2027-03-11", "2027-04-23",
  "2027-05-01", "2027-05-16", "2027-05-17", "2027-05-18", "2027-05-19",
  "2027-07-15", "2027-08-30", "2027-10-29",
  "2028-01-01", "2028-02-26", "2028-02-27", "2028-02-28", "2028-04-23",
  "2028-05-01", "2028-05-05", "2028-05-06", "2028-05-07", "2028-05-08",
  "2028-05-19", "2028-07-15", "2028-08-30", "2028-10-29",
];

export const HOLIDAYS_COVER_FROM = "2026-01-01";
export const HOLIDAYS_COVER_UNTIL = "2028-12-31";

/** Son kapanış bu kadar seans (kriptoda gün) gerideyse ekranda bayat yazılır. */
export const STALE_LAG = 3;

/** BIST kapanışı 18:10 (Python SESSION_CLOSE). */
const SESSION_CLOSE_MINUTES = 18 * 60 + 10;

const HOLIDAY_SET = new Set(TR_HOLIDAYS);
const DAY_MS = 24 * 60 * 60 * 1000;

function toUtc(isoDate: string): number {
  const [year, month, day] = isoDate.slice(0, 10).split("-").map(Number);
  return Date.UTC(year, month - 1, day);
}

function fromUtc(ms: number): string {
  return new Date(ms).toISOString().slice(0, 10);
}

export function addDays(isoDate: string, days: number): string {
  return fromUtc(toUtc(isoDate) + days * DAY_MS);
}

export function isSessionDay(isoDate: string): boolean {
  const weekday = new Date(toUtc(isoDate)).getUTCDay();
  if (weekday === 0 || weekday === 6) return false;
  return !HOLIDAY_SET.has(isoDate.slice(0, 10));
}

function istanbulNow(now: Date): { date: string; minutes: number } {
  const parts = Object.fromEntries(new Intl.DateTimeFormat("en-CA", {
    timeZone: "Europe/Istanbul",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(now).map((part) => [part.type, part.value]));
  const hour = parts.hour === "24" ? 0 : Number(parts.hour);
  return { date: `${parts.year}-${parts.month}-${parts.day}`, minutes: hour * 60 + Number(parts.minute) };
}

export function usesCalendarDays(assetType: string): boolean {
  return assetType === "crypto";
}

/** Şu an beklenen son kapanış günü (hisse/gümüş seans, kripto UTC günü). */
export function expectedCloseDate(assetType: string, now: Date): string {
  if (usesCalendarDays(assetType)) return addDays(now.toISOString().slice(0, 10), -1);
  const local = istanbulNow(now);
  let day = local.date;
  if (local.minutes < SESSION_CLOSE_MINUTES || !isSessionDay(day)) day = addDays(day, -1);
  while (!isSessionDay(day)) day = addDays(day, -1);
  return day;
}

/**
 * Son kapanışın kaç seans (kriptoda takvim günü) geride olduğu: kapanış
 * gününden sonra, beklenen güne kadar (dahil) kaç seans/gün geçti. Hafta sonu
 * ve tatil sayılmaz; beklenenden yeni bir kapanış 0 sayılır.
 */
export function closeLag(assetType: string, closeDate: string, now: Date): number {
  const expected = expectedCloseDate(assetType, now);
  const start = closeDate.slice(0, 10);
  if (start >= expected) return 0;
  if (usesCalendarDays(assetType)) return Math.round((toUtc(expected) - toUtc(start)) / DAY_MS);
  let lag = 0;
  for (let day = addDays(start, 1); day <= expected; day = addDays(day, 1)) {
    if (isSessionDay(day)) lag += 1;
  }
  return lag;
}

export function isStale(assetType: string, closeDate: string, now: Date): boolean {
  return closeLag(assetType, closeDate, now) >= STALE_LAG;
}
