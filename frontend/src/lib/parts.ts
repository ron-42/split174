import type { InvoiceLine, Part, SharedView } from "./types";

/** What one part of a line was for, in words. */
export function partName(view: SharedView, line: InvoiceLine, part: Part): string {
  const titles = view.items.filter((i) => part.item_ids.includes(i.id)).map((i) => i.title);
  const entry = view.entries.find((found) => found.id === part.entry_id);
  if (titles.length > 0) return titles.join(", ");
  if (entry) return entry.description;
  // A line that isn't split by hours, such as a fixed fee, is its own description.
  return part.hours ? "Hours missing from the time log" : line.description;
}
