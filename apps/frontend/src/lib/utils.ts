import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

const timeFmt = new Intl.DateTimeFormat(undefined, {
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});
const dateTimeFmt = new Intl.DateTimeFormat(undefined, {
  year: "numeric",
  month: "short",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

function safeDate(iso: string): Date | null {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? null : d;
}

export function formatTime(iso: string): string {
  const d = safeDate(iso);
  return d ? timeFmt.format(d) : iso;
}

export function formatDateTime(iso: string): string {
  const d = safeDate(iso);
  return d ? dateTimeFmt.format(d) : iso;
}

function pad2(n: number): string {
  return String(n).padStart(2, "0");
}

/** `2026-11-25 14:00 UTC`. Graph times are UTC; showing them as such keeps every reader on the same clock. */
export function formatUtc(iso: string): string {
  const d = safeDate(iso);
  if (!d) return iso;
  return `${d.getUTCFullYear()}-${pad2(d.getUTCMonth() + 1)}-${pad2(d.getUTCDate())} ${pad2(d.getUTCHours())}:${pad2(d.getUTCMinutes())} UTC`;
}

/** `2026-11-25 14:00 UTC to 15:30 UTC`; the end drops its date when it is the same day. */
export function formatUtcRange(from: string, until: string): string {
  const a = formatUtc(from);
  const b = formatUtc(until);
  const sameDay = a.slice(0, 10) === b.slice(0, 10) && a.length === b.length;
  return `${a} to ${sameDay ? b.slice(11) : b}`;
}
