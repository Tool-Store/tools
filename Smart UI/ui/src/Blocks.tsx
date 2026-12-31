import { useEffect, useId, useState } from "react";
import {
  type Block, type ButtonBlock, flatten, type ProgressBlock, type StatBlock, type TableBlock, type TabsBlock, type TextBlock,
} from "./app-view";
import { Chart } from "./Chart";
import { Entries } from "./Entries";
import { display, toNumber } from "./formulas";
import { InputField } from "./InputField";
import { useSmartAppState } from "./useSmartApp";

export function Blocks({ blocks }: { blocks: Block[] }) {
  const { isShown } = useSmartAppState();
  return blocks.map((block, index) => isShown(block) && <BlockView key={index} block={block} />);
}

function BlockView({ block }: { block: Block }) {
  switch (block.type) {
    case "text":
      return <Words block={block} />;
    case "stat":
      return <Stat block={block} />;
    case "progress":
      return <Progress block={block} />;
    case "table":
      return <FixedTable block={block} />;
    case "chart":
      return <Chart block={block} />;
    case "entries":
      return <section className="stack"><Entries title={block.title} view={block.view} groupBy={block.group_by} /></section>;
    case "input":
      return <InputField field={block} />;
    case "button":
      return <ActionButton block={block} />;
    case "row": {
      const isButtonGrid = block.blocks.every((inner) => inner.type === "button");
      return <div className={isButtonGrid ? "row buttons" : "row"}><Blocks blocks={block.blocks} /></div>;
    }
    case "card":
      return (
        <section className="stack card">
          {block.title && <h2>{block.title}</h2>}
          <Blocks blocks={block.blocks} />
        </section>
      );
    case "tabs":
      return <Tabs block={block} />;
  }
}

function Words({ block }: { block: TextBlock }) {
  const { fill } = useSmartAppState();
  if (block.style === "heading") return <h2>{fill(block.text)}</h2>;
  return <p className={`words ${block.style}`}>{fill(block.text)}</p>;
}

function Stat({ block }: { block: StatBlock }) {
  const { resolve } = useSmartAppState();
  const value = resolve(block.value);
  return (
    <div className="stat">
      <span>{block.label}</span>
      <strong>{block.format === "text" ? display(value) : formatNumber(toNumber(value), block)}</strong>
    </div>
  );
}

function formatNumber(value: number, { format, currency, decimals }: StatBlock): string {
  if (!Number.isFinite(value)) return "–";
  const digits: Intl.NumberFormatOptions = decimals === null
    ? { maximumFractionDigits: 2 }
    : { minimumFractionDigits: decimals, maximumFractionDigits: decimals };
  if (format === "currency") {
    const cents = decimals === null ? { trailingZeroDisplay: "stripIfInteger" as const } : digits;
    return value.toLocaleString(undefined, { style: "currency", currency, ...cents });
  }
  return value.toLocaleString(undefined, digits) + (format === "percent" ? "%" : "");
}

function Progress({ block }: { block: ProgressBlock }) {
  const { resolve } = useSmartAppState();
  const id = useId();
  const value = toNumber(resolve(block.value));
  const goal = toNumber(resolve(block.goal));
  const share = goal > 0 && Number.isFinite(value) ? Math.min(Math.max(value / goal, 0), 1) : 0;
  return (
    <div className="progress">
      <label htmlFor={id}>{block.label}</label>
      <span>{display(value)} of {display(goal)}</span>
      <progress id={id} value={share} max={1} />
    </div>
  );
}

function FixedTable({ block }: { block: TableBlock }) {
  const { fill } = useSmartAppState();
  return (
    <div className="table-scroll" tabIndex={0} role="region" aria-label={block.columns.join(", ")}>
      <table>
        <thead>
          <tr>{block.columns.map((column) => <th key={column} scope="col">{column}</th>)}</tr>
        </thead>
        <tbody>
          {block.rows.map((row, index) => (
            <tr key={index}>
              {row.map((cell, column) => (
                <td key={column} className={typeof cell === "number" ? "number" : ""}>
                  {typeof cell === "number" ? display(cell) : fill(cell)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ActionButton({ block }: { block: ButtonBlock }) {
  const { press, fill, isTrue, busy, editing, status, hasChat } = useSmartAppState();
  if (block.action === "send_to_chat" && !hasChat) return null;
  const isSave = block.action === "save";
  // Not a submit button: some chat apps block form submission inside their frame.
  return (
    <div className="action">
      <button
        type="button"
        className={block.style}
        disabled={(busy && block.action !== "set") || (block.disabled_if !== null && isTrue(block.disabled_if))}
        onClick={() => press(block)}
      >
        {isSave && editing ? "Save changes" : fill(block.label)}
      </button>
      {status?.button === block.label && <StatusLine />}
    </div>
  );
}

export function StatusLine() {
  const { status } = useSmartAppState();
  if (!status) return null;
  return <p className={`status ${status.kind}`} role={status.kind === "error" ? "alert" : "status"}>{status.text}</p>;
}

function Tabs({ block }: { block: TabsBlock }) {
  const { editing } = useSmartAppState();
  const [open, setOpen] = useState(0);
  const formTab = block.tabs.findIndex((tab) => flatten(tab.blocks).some((inner) => inner.type === "button" && inner.action === "save"));

  // The entry being edited may be listed on a different tab from the form.
  useEffect(() => {
    if (editing && formTab >= 0) setOpen(formTab);
  }, [editing, formTab]);

  return (
    <div className="stack">
      <div className="tab-list" role="group" aria-label="Views">
        {block.tabs.map((tab, index) => (
          <button key={index} type="button" className="tab" aria-pressed={index === open} onClick={() => setOpen(index)}>
            {tab.label}
          </button>
        ))}
      </div>
      <div className="stack" key={open}>
        <Blocks blocks={block.tabs[open].blocks} />
      </div>
    </div>
  );
}
