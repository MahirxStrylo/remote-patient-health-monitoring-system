import { format } from 'date-fns';

export function parseUtcDate(value: string | null | undefined): Date | null {
  if (!value) return null;
  const trimmed = value.trim();
  if (!trimmed) return null;
  // Normalize naive ISO strings (missing trailing Z or offset) as UTC so local conversion is accurate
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
