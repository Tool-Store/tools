export type Value = string | number | boolean | string[];
export type Entry = { id: string; answers: Record<string, Value>; submitted_at: string };

/** A formula parsed by formulas.py: ["value", x], ["name", id] or [operation, ...trees]. */
export type Tree = [string, ...unknown[]];
export type Scope = { values: Record<string, Value>; entries: Entry[]; entryCount: number };

const DAY_MS = 86_400_000;

export function toNumber(value: Value): number {
  if (Array.isArray(value)) return value.length;
  return Number(value);
}

function isTrue(value: Value): boolean {
  return Array.isArray(value) ? value.length > 0 : Boolean(value);
}

function sameValue(a: Value, b: Value): boolean {
  return String(a).trim() === String(b).trim();
}

function has(value: Value, wanted: Value): boolean {
  if (Array.isArray(value)) return value.includes(String(wanted));
  return String(value).toLowerCase().includes(String(wanted).toLowerCase());
}

function add(a: Value, b: Value): Value {
  const isText = [a, b].some((part) => typeof part === "string" && part !== "");
  return isText ? `${a}${b}` : toNumber(a) + toNumber(b);
}

/** Dates and times are compared as text, which sorts them correctly. */
function compare(a: Value, b: Value): number {
  const [x, y] = [toNumber(a), toNumber(b)];
  if (Number.isNaN(x) || Number.isNaN(y)) return String(a).localeCompare(String(b));
  return x - y;
}

function today(): string {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60_000).toISOString().slice(0, 10);
}

function round(value: number, decimals = 0): number {
  const factor = 10 ** decimals;
  return Math.round(value * factor) / factor;
}

const OPERATIONS: Record<string, (...args: Value[]) => Value> = {
  "+": add,
  "-": (a, b) => toNumber(a) - toNumber(b),
  "*": (a, b) => toNumber(a) * toNumber(b),
  "/": (a, b) => toNumber(a) / toNumber(b),
  "%": (a, b) => ((toNumber(a) % toNumber(b)) + toNumber(b)) % toNumber(b),
  "**": (a, b) => toNumber(a) ** toNumber(b),
  "==": sameValue,
  "!=": (a, b) => !sameValue(a, b),
  "<": (a, b) => compare(a, b) < 0,
  "<=": (a, b) => compare(a, b) <= 0,
  ">": (a, b) => compare(a, b) > 0,
  ">=": (a, b) => compare(a, b) >= 0,
  not: (a) => !isTrue(a),
  min: (...args) => Math.min(...args.map(toNumber)),
  max: (...args) => Math.max(...args.map(toNumber)),
  round: (a, decimals = 0) => round(toNumber(a), toNumber(decimals)),
  floor: (a) => Math.floor(toNumber(a)),
  ceil: (a) => Math.ceil(toNumber(a)),
  abs: (a) => Math.abs(toNumber(a)),
  sqrt: (a) => Math.sqrt(toNumber(a)),
  log: (a) => Math.log(toNumber(a)),
  length: (a) => (Array.isArray(a) ? a.length : String(a).length),
  contains: has,
  today,
  days_between: (start, end) => Math.round((Date.parse(String(end)) - Date.parse(String(start))) / DAY_MS),
  random: (low, high) => Math.floor(Math.random() * (toNumber(high) - toNumber(low) + 1)) + toNumber(low),
};

function countEntries({ entries, entryCount }: Scope, field?: Value, wanted?: Value): number {
  if (field === undefined) return entryCount;
  const answers = entries.map((entry) => entry.answers[String(field)]).filter((answer) => answer !== undefined);
  if (wanted === undefined) return answers.length;
  return answers.filter((answer) => (Array.isArray(answer) ? has(answer, wanted) : sameValue(answer, wanted))).length;
}

function summarise(operation: string, entries: Entry[], field: Value): number {
  const numbers = entries.map((entry) => toNumber(entry.answers[String(field)] ?? Number.NaN)).filter(Number.isFinite);
  const total = numbers.reduce((sum, number) => sum + number, 0);
  if (operation === "total" || numbers.length === 0) return total;
  if (operation === "average") return total / numbers.length;
  return operation === "lowest" ? Math.min(...numbers) : Math.max(...numbers);
}

export function evaluate(tree: Tree, scope: Scope): Value {
  const [operation, ...parts] = tree;
  if (operation === "value") return parts[0] as Value;
  if (operation === "name") return scope.values[parts[0] as string] ?? "";

  const trees = parts as Tree[];
  if (operation === "when") return evaluate(isTrue(evaluate(trees[0], scope)) ? trees[1] : trees[2], scope);
  if (operation === "and") return trees.every((part) => isTrue(evaluate(part, scope)));
  if (operation === "or") return trees.some((part) => isTrue(evaluate(part, scope)));

  const args = trees.map((part) => evaluate(part, scope));
  if (operation === "count") return countEntries(scope, args[0], args[1]);
  if (["total", "average", "lowest", "highest"].includes(operation)) return summarise(operation, scope.entries, args[0]);
  return OPERATIONS[operation](...args);
}

/** A value as people read it. */
export function display(value: Value): string {
  if (Array.isArray(value)) return value.join(", ");
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "string") return value;
  return Number.isFinite(value) ? value.toLocaleString(undefined, { maximumFractionDigits: 2 }) : "–";
}
