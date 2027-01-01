import { display } from "./formulas";

export type TallyRow = { label: string; amount: number };

/** One bar for each answer, with its number beside it: easier to compare than a chart with axes. */
export function Tally({ rows }: { rows: TallyRow[] }) {
  const highest = Math.max(...rows.map(({ amount }) => amount));
  return (
    <ul className="tally">
      {rows.map(({ label, amount }) => (
        <li key={label}>
          <span>{label}</span>
          <strong>{display(amount)}</strong>
          <div className="tally-track" aria-hidden="true">
            <div style={{ width: `${(Math.max(amount, 0) / highest) * 100}%` }} />
          </div>
        </li>
      ))}
    </ul>
  );
}
