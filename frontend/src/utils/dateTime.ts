import { differenceInMinutes, format, formatDistanceToNow } from 'date-fns';

/**
 * Parse an ISO-8601 timestamp string as UTC if it carries no timezone designator,
 * so JavaScript always converts it accurately into the viewer's browser local timezone.
 */
export function parseUtcDate(value: string | null | undefined): Date | null {
  if (!value) return null;
  let trimmed = value.trim();
  if (!trimmed) return null;

  // Normalize SQL space separator ("YYYY-MM-DD HH:MM:SS...") to ISO "T"
  trimmed = trimmed.replace(/^(\d{4}-\d{2}-\d{2})\s+/, '$1T');

  // Normalize short numeric offsets like "+00" to "+00:00"
  if (/[+-]\d{2}$/.test(trimmed)) {
    trimmed = `${trimmed}:00`;
  }

  // Append "Z" when no explicit timezone offset ("Z" or "+HH:MM" / "-HHMM") is present
  const hasZone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(trimmed);
  const normalized = hasZone ? trimmed : `${trimmed}Z`;

  const parsed = new Date(normalized);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

export function formatLocalDateTime(value: string | null | undefined): string {
  const dt = parseUtcDate(value);
  if (!dt) return '—';
  return format(dt, 'MMM d, yyyy · h:mm:ss a');
}

export function formatLocalShortDateTime(value: string | null | undefined): string {
  const dt = parseUtcDate(value);
  if (!dt) return '—';
  return format(dt, 'MMM d, h:mm a');
}

export function formatLocalTimeOnly(value: string | null | undefined): string {
  const dt = parseUtcDate(value);
  if (!dt) return '—';
  return format(dt, 'h:mm:ss a');
}

export function formatLocalDistance(value: string | null | undefined, fallback = '—'): string {
  const dt = parseUtcDate(value);
  if (!dt) return fallback;
  return formatDistanceToNow(dt, { addSuffix: true });
}

export function getUtcMinutesAgo(value: string | null | undefined): number | null {
  const dt = parseUtcDate(value);
  if (!dt) return null;
  return differenceInMinutes(new Date(), dt);
}

export function getUtcAgeMs(value: string | null | undefined): number | null {
  const dt = parseUtcDate(value);
  if (!dt) return null;
  return Date.now() - dt.getTime();
}
