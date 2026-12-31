import type { CallToolResult } from "@modelcontextprotocol/client";
import type { Entry, Tree, Value } from "./formulas";

type Shared = { show_if: string | null };
type NumberOrFormula = number | string;

export type TextBlock = Shared & {
  type: "text";
  text: string;
  style: "body" | "heading" | "note" | "success" | "warning";
};
export type StatBlock = Shared & {
  type: "stat";
  label: string;
  value: NumberOrFormula;
  format: "number" | "currency" | "percent" | "text";
  currency: string;
  decimals: number | null;
};
export type ProgressBlock = Shared & { type: "progress"; label: string; value: NumberOrFormula; goal: NumberOrFormula };
export type TableBlock = Shared & { type: "table"; columns: string[]; rows: NumberOrFormula[][] };
export type ChartBlock = Shared & {
  type: "chart";
  kind: "bar" | "line" | "pie";
  title: string;
  labels: string[];
  series: { name: string; values: NumberOrFormula[] }[];
  group_by: string | null;
  add_up: string | null;
};
export type EntriesBlock = Shared & {
  type: "entries";
  title: string;
  view: "list" | "table" | "board";
  group_by: string | null;
};
export type InputBlock = Shared & {
  type: "input";
  id: string;
  label: string;
  input_type:
    | "text" | "long_text" | "number" | "email" | "phone" | "date" | "time"
    | "dropdown" | "choice" | "multi_choice" | "slider" | "rating" | "switch";
  placeholder: string | null;
  required: boolean;
  options: string[];
  default: Value | null;
  min_value: number | null;
  max_value: number | null;
  step: number | null;
};
export type ButtonBlock = Shared & {
  type: "button";
  label: string;
  action: "save" | "set" | "send_to_chat" | "open_link";
  set: Record<string, Value>;
  message: string | null;
  link: string | null;
  style: "primary" | "secondary";
  disabled_if: string | null;
};
export type RowBlock = Shared & { type: "row"; blocks: Block[] };
export type CardBlock = Shared & { type: "card"; title: string | null; blocks: Block[] };
export type TabsBlock = Shared & { type: "tabs"; tabs: { label: string; blocks: Block[] }[] };
export type Block =
  | TextBlock | StatBlock | ProgressBlock | TableBlock | ChartBlock | EntriesBlock
  | InputBlock | ButtonBlock | RowBlock | CardBlock | TabsBlock;

export type Recipe = {
  title: string;
  responses_title: string;
  accent: string;
  variables: Record<string, Value>;
  blocks: Block[];
};

/** Matches AppView in apps.py. */
export type AppView = {
  app_id: string;
  recipe: Recipe;
  formulas: Record<string, Tree>;
  values: Record<string, Value>;
  responses: Entry[];
  /** Known even when the entries themselves are kept private. */
  entry_count: number;
  can_manage: boolean;
  shows_entries: boolean;
  is_shared: boolean;
  share_link: string | null;
};

/** Every block, nested ones included. Blocks for which `keep` is false are skipped with everything inside them. */
export function flatten(blocks: Block[], keep: (block: Block) => boolean = () => true): Block[] {
  return blocks.filter(keep).flatMap((block) => {
    if (block.type === "tabs") return [block, ...block.tabs.flatMap((tab) => flatten(tab.blocks, keep))];
    return "blocks" in block ? [block, ...flatten(block.blocks, keep)] : [block];
  });
}

export function inputsIn(blocks: Block[]): InputBlock[] {
  return blocks.filter((block) => block.type === "input");
}

export function readView(result: CallToolResult): AppView {
  if (result.isError || !result.structuredContent) {
    const message = result.content.find((item) => item.type === "text")?.text;
    throw new Error(message ?? "Smart UI sent no app to show. Ask for it again.");
  }
  return result.structuredContent as AppView;
}

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}
