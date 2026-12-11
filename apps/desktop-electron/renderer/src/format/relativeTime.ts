/** How long ago something was, in plain words: "3 days ago". Older than a month it is the date. */
import { formatDate, toDate, type DateInput, type DateOptions } from "./dates";

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

function unit(count: number, word: string): string {
  return `${count} ${word}${count === 1 ? "" : "s"} ago`;
}

export function formatAgo(value: DateInput, options: DateOptions = {}): string {
  const date = toDate(value);
  if (!date) return "";
  const now = options.now ?? new Date();
  const elapsed = now.getTime() - date.getTime();
  if (elapsed < MINUTE) return "just now";
  if (elapsed < HOUR) return unit(Math.floor(elapsed / MINUTE), "minute");
  if (elapsed < DAY) return unit(Math.floor(elapsed / HOUR), "hour");
  if (elapsed < 30 * DAY) return unit(Math.floor(elapsed / DAY), "day");
  return formatDate(date, { ...options, now, year: date.getFullYear() !== now.getFullYear() });
}
