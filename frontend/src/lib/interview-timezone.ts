/**
 * Native IANA timezone conversion and formatting utilities using `Intl.DateTimeFormat`.
 * Ensures interview wall-clock inputs (`YYYY-MM-DDTHH:mm`) are interpreted and displayed
 * in the selected IANA timezone (e.g., `Asia/Kathmandu`) regardless of browser timezone.
 */

interface WallClockParts {
  year: number;
  month: number;
  day: number;
  hour: number;
  minute: number;
  second: number;
}

/** Strict minute-precision HTML `<input type="datetime-local">` format (rejects seconds). */
const LOCAL_DATETIME_RE = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/;

const HOUR_MS = 3_600_000;

/**
 * Offset sampling envelope around the initial UTC anchor (`centerMs`).
 * Captures pre- and post-transition UTC offsets for transitions of arbitrary duration
 * (15m, 30m, 45m, 60m, 120m, or 24h dateline jumps) without assuming a fixed DST shift.
 */
const OFFSET_SAMPLE_DELTAS_MS = [
  -36 * HOUR_MS,
  -12 * HOUR_MS,
  0,
  12 * HOUR_MS,
  36 * HOUR_MS,
] as const;

export type ZonedConversionErrorCode =
  | "INVALID_TIMEZONE"
  | "MISSING_INPUT"
  | "INVALID_FORMAT"
  | "INVALID_TIME"
  | "INVALID_DATE"
  | "NONEXISTENT_TIME"
  | "AMBIGUOUS_TIME";

export type ZonedConversionResult =
  | { ok: true; iso: string }
  | { ok: false; code: ZonedConversionErrorCode; error: string };

export function isValidIanaTimeZone(timeZone: string): boolean {
  const cleaned = typeof timeZone === "string" ? timeZone.trim() : "";
  if (!cleaned) return false;
  try {
    new Intl.DateTimeFormat("en-US", { timeZone: cleaned });
    return true;
  } catch {
    return false;
  }
}

function createWallClockFormatter(timeZone: string): Intl.DateTimeFormat {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  });
}

function getWallClockParts(date: Date, formatter: Intl.DateTimeFormat): WallClockParts {
  const map: Record<string, number> = {};
  for (const part of formatter.formatToParts(date)) {
    if (part.type !== "literal") {
      map[part.type] = Number.parseInt(part.value, 10);
    }
  }
  return {
    year: map.year ?? 0,
    month: map.month ?? 0,
    day: map.day ?? 0,
    hour: map.hour === 24 ? 0 : (map.hour ?? 0),
    minute: map.minute ?? 0,
    second: map.second ?? 0,
  };
}

function offsetAtUtcMs(utcMs: number, formatter: Intl.DateTimeFormat): number {
  const p = getWallClockParts(new Date(utcMs), formatter);
  const projectedAsUtcMs = Date.UTC(
    p.year,
    p.month - 1,
    p.day,
    p.hour,
    p.minute,
    p.second,
  );
  return projectedAsUtcMs - utcMs;
}

function partsMatchTarget(actual: WallClockParts, target: WallClockParts): boolean {
  return (
    actual.year === target.year &&
    actual.month === target.month &&
    actual.day === target.day &&
    actual.hour === target.hour &&
    actual.minute === target.minute &&
    actual.second === target.second
  );
}

/**
 * Convert a strict minute-precision `datetime-local` string (`YYYY-MM-DDTHH:mm`)
 * interpreted in `timeZone` into an authoritative UTC ISO-8601 timestamp.
 *
 * Uses offset-envelope candidate discovery + exact back-projection:
 * - Rejects invalid IANA timezones, missing/malformed inputs, seconds, invalid times,
 *   invalid calendar dates, nonexistent DST/offset gaps, and ambiguous DST/offset overlaps.
 * - Never assumes a fixed DST transition duration.
 */
export function zonedDateTimeLocalToUtcIso(
  localInput: string,
  timeZone: string,
): ZonedConversionResult {
  const tz = typeof timeZone === "string" ? timeZone.trim() : "";
  if (!isValidIanaTimeZone(tz)) {
    return {
      ok: false,
      code: "INVALID_TIMEZONE",
      error: `Invalid IANA timezone "${tz || "(empty)"}".`,
    };
  }

  const raw = typeof localInput === "string" ? localInput.trim() : "";
  if (!raw) {
    return {
      ok: false,
      code: "MISSING_INPUT",
      error: "Please enter a date and time.",
    };
  }

  const match = LOCAL_DATETIME_RE.exec(raw);
  const [, yStr, mStr, dStr, hStr, minStr] = match ?? [];
  if (!yStr || !mStr || !dStr || !hStr || !minStr) {
    return {
      ok: false,
      code: "INVALID_FORMAT",
      error: "Please enter a valid date and time (YYYY-MM-DDTHH:mm).",
    };
  }

  const year = Number.parseInt(yStr, 10);
  const month = Number.parseInt(mStr, 10);
  const day = Number.parseInt(dStr, 10);
  const hour = Number.parseInt(hStr, 10);
  const minute = Number.parseInt(minStr, 10);

  // Validate time components explicitly before UTC arithmetic to prevent rollover disguise
  if (hour < 0 || hour > 23 || minute < 0 || minute > 59) {
    return {
      ok: false,
      code: "INVALID_TIME",
      error: "Please enter a valid time (00:00 to 23:59).",
    };
  }

  if (month < 1 || month > 12 || day < 1 || day > 31) {
    return {
      ok: false,
      code: "INVALID_DATE",
      error: "Please enter a valid calendar date.",
    };
  }

  const targetUtcMs = Date.UTC(year, month - 1, day, hour, minute, 0);
  const calendarCheck = new Date(targetUtcMs);
  if (
    calendarCheck.getUTCFullYear() !== year ||
    calendarCheck.getUTCMonth() !== month - 1 ||
    calendarCheck.getUTCDate() !== day
  ) {
    return {
      ok: false,
      code: "INVALID_DATE",
      error: "Please enter a valid calendar date.",
    };
  }

  const target: WallClockParts = { year, month, day, hour, minute, second: 0 };
  const formatter = createWallClockFormatter(tz);

  // Anchor near the true UTC instant so extreme offsets (UTC+14 / UTC-12) are centered
  const centerMs = targetUtcMs - offsetAtUtcMs(targetUtcMs, formatter);
  const distinctOffsets = new Set<number>();
  for (const deltaMs of OFFSET_SAMPLE_DELTAS_MS) {
    distinctOffsets.add(offsetAtUtcMs(centerMs + deltaMs, formatter));
  }

  const validInstants: number[] = [];
  for (const offsetMs of distinctOffsets) {
    const candidateMs = targetUtcMs - offsetMs;
    const projected = getWallClockParts(new Date(candidateMs), formatter);
    if (partsMatchTarget(projected, target)) {
      validInstants.push(candidateMs);
    }
  }
  validInstants.sort((a, b) => a - b);

  if (validInstants.length === 0) {
    return {
      ok: false,
      code: "NONEXISTENT_TIME",
      error: `The time ${raw} does not exist in ${tz} due to a daylight saving or offset transition.`,
    };
  }

  if (validInstants.length > 1) {
    return {
      ok: false,
      code: "AMBIGUOUS_TIME",
      error: `The time ${raw} occurs more than once in ${tz} due to a daylight saving or offset transition. Please choose an unambiguous time.`,
    };
  }

  const resolvedMs = validInstants[0];
  if (resolvedMs === undefined) {
    return {
      ok: false,
      code: "NONEXISTENT_TIME",
      error: `The time ${raw} could not be resolved in ${tz}.`,
    };
  }

  return { ok: true, iso: new Date(resolvedMs).toISOString() };
}

/**
 * Convert a backend UTC ISO string into a `YYYY-MM-DDTHH:mm` wall-clock value
 * in the interview's recorded `timeZone` for populating `datetime-local` edit inputs.
 */
export function utcIsoToDateTimeLocalInTimeZone(utcIso: string, timeZone: string): string {
  const parsed = new Date(utcIso);
  if (Number.isNaN(parsed.getTime())) return "";
  const tz = isValidIanaTimeZone(timeZone) ? timeZone.trim() : "UTC";
  const formatter = createWallClockFormatter(tz);
  const p = getWallClockParts(parsed, formatter);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${p.year}-${pad(p.month)}-${pad(p.day)}T${pad(p.hour)}:${pad(p.minute)}`;
}

/**
 * Format a UTC ISO timestamp explicitly in `timeZone` (never silently using browser-local time
 * while displaying a different timezone label). Falls back safely to UTC if `timeZone` is invalid.
 */
export function formatDateTimeInTimeZone(
  utcIso: string | null | undefined,
  timeZone: string | null | undefined,
): string {
  if (!utcIso) return "—";
  const parsed = new Date(utcIso);
  if (Number.isNaN(parsed.getTime())) return "—";
  const tz = timeZone && isValidIanaTimeZone(timeZone) ? timeZone.trim() : "UTC";
  return new Intl.DateTimeFormat(undefined, {
    timeZone: tz,
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  }).format(parsed);
}
