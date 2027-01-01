import type { InputBlock } from "./app-view";
import type { Entry, Value } from "./formulas";

// Spreadsheets run cells that start like this as formulas, and visitors choose what they type.
const FORMULA_START = /^\s*[=+\-@]/;

/** Saved entries as rows for a spreadsheet, with a heading for each field. */
export function toSheet(fields: InputBlock[], entries: Entry[], separator: "," | "\t"): string {
  const headings = [...fields.map(({ label }) => label), "Saved at"];
  const rows = entries.map((entry) => [...fields.map(({ id }) => entry.answers[id]), entry.submitted_at]);
  return [headings, ...rows].map((row) => row.map(cell).join(separator)).join("\r\n");
}

function cell(value: Value | undefined): string {
  if (value === undefined) return "";
  if (typeof value === "number") return String(value);
  if (typeof value === "boolean") return value ? "Yes" : "No";
  const text = Array.isArray(value) ? value.join(", ") : value;
  return `"${(FORMULA_START.test(text) ? `'${text}` : text).replaceAll('"', '""')}"`;
}

export function sheetFileName(title: string): string {
  return `${title.replace(/[^\p{L}\p{N}]+/gu, "-").replace(/^-|-$/g, "") || "entries"}.csv`;
}
