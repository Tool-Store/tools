import { useDocumentTheme } from "@modelcontextprotocol/ext-apps/react";
import {
  ArcElement, BarController, BarElement, CategoryScale, Chart as ChartJs, type ChartConfiguration, DoughnutController,
  Legend, LinearScale, LineController, LineElement, PointElement, Tooltip,
} from "chart.js";
import { useEffect, useRef } from "react";
import type { ChartBlock, InputBlock } from "./app-view";
import { display, type Entry, toNumber } from "./formulas";
import { Tally } from "./Tally";
import { useSmartAppState } from "./useSmartApp";

ChartJs.register(
  ArcElement, BarController, BarElement, CategoryScale, DoughnutController, Legend, LinearScale, LineController,
  LineElement, PointElement, Tooltip,
);

const MAX_SLICES = 8;
const MAX_TALLY_ROWS = 10;

type ChartData = { labels: string[]; series: { name: string; values: number[] }[] };

export function Chart({ block }: { block: ChartBlock }) {
  const { resolve, responses, inputs } = useSmartAppState();
  const group = inputs.find((field) => field.id === block.group_by);
  const data: ChartData = group
    ? groupEntries(block, group, responses)
    : { labels: block.labels, series: block.series.map(({ name, values }) => ({ name, values: values.map((value) => toNumber(resolve(value))) })) };
  const isEmpty = data.series.every(({ values }) => !values.some(Boolean));
  const isTally = block.kind === "bar" && group !== undefined && data.labels.length <= MAX_TALLY_ROWS;

  return (
    <figure className="chart">
      <figcaption>{block.title}</figcaption>
      {isEmpty && <p className="words note">Nothing to show yet.</p>}
      {!isEmpty && isTally && <Tally rows={data.labels.map((label, index) => ({ label, amount: data.series[0].values[index] }))} />}
      {!isEmpty && !isTally && <DrawnChart kind={block.kind} title={block.title} data={data} />}
    </figure>
  );
}

function DrawnChart({ kind, title, data }: { kind: ChartBlock["kind"]; title: string; data: ChartData }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const theme = useDocumentTheme();
  const drawn = JSON.stringify(data);

  useEffect(() => {
    const chart = new ChartJs(canvas.current!, chartConfig(kind, JSON.parse(drawn), readColours(canvas.current!)));
    return () => chart.destroy();
  }, [kind, drawn, theme]);

  return (
    <>
      <div className="canvas"><canvas ref={canvas} role="img" aria-label={`${title}. The numbers are in the table below.`} /></div>
      <Numbers data={data} />
    </>
  );
}

function Numbers({ data }: { data: ChartData }) {
  return (
    <details>
      <summary>Show numbers</summary>
      <table>
        <thead>
          <tr><th scope="col">Item</th>{data.series.map(({ name }) => <th key={name} scope="col">{name}</th>)}</tr>
        </thead>
        <tbody>
          {data.labels.map((label, index) => (
            <tr key={index}>
              <td>{label}</td>
              {data.series.map(({ name, values }) => <td key={name} className="number">{display(values[index])}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </details>
  );
}

function groupEntries(block: ChartBlock, group: InputBlock, entries: Entry[]): ChartData {
  // Fixed options keep their order and colour even while nobody has picked them.
  const totals = new Map<string, number>(group.options.map((option) => [option, 0]));
  for (const { answers } of entries) {
    const answer = answers[group.id];
    if (answer === undefined) continue;
    const amount = block.add_up ? toNumber(answers[block.add_up] ?? 0) : 1;
    for (const part of Array.isArray(answer) ? answer : [display(answer)]) totals.set(part, (totals.get(part) ?? 0) + amount);
  }
  let rows = [...totals];
  if (group.options.length === 0) rows.sort(([a], [b]) => a.localeCompare(b, undefined, { numeric: true }));
  if (block.kind === "pie" && rows.length > MAX_SLICES) {
    const other = rows.slice(MAX_SLICES - 1).reduce((sum, [, amount]) => sum + amount, 0);
    rows = [...rows.slice(0, MAX_SLICES - 1), ["Other", other]];
  }
  return { labels: rows.map(([label]) => label), series: [{ name: block.add_up ? "Total" : "Entries", values: rows.map(([, amount]) => amount) }] };
}

type Colours = { series: string[]; surface: string; text: string; grid: string; font: string };

/** The canvas can't use CSS variables, so read the colours the browser worked out for the current theme. */
function readColours(canvas: HTMLCanvasElement): Colours {
  const probe = canvas.parentElement!.appendChild(document.createElement("i"));
  const read = (variable: string) => {
    probe.style.color = `var(${variable})`;
    return getComputedStyle(probe).color;
  };
  const colours = {
    series: Array.from({ length: MAX_SLICES }, (_, index) => read(`--series-${index + 1}`)),
    surface: read("--surface"),
    text: read("--ink-soft"),
    grid: read("--grid"),
    font: getComputedStyle(probe).fontFamily,
  };
  probe.remove();
  return colours;
}

function chartConfig(kind: ChartBlock["kind"], data: ChartData, colours: Colours): ChartConfiguration {
  const isPie = kind === "pie";
  const isWhole = data.series.every(({ values }) => values.every(Number.isInteger));
  const text = { color: colours.text, font: { family: colours.font, size: 12 } };
  return {
    type: isPie ? "doughnut" : kind,
    data: {
      labels: data.labels,
      datasets: data.series.map(({ name, values }, index) => ({
        label: name,
        data: values,
        ...markStyle(kind, isPie ? colours.series : colours.series[index], colours.surface),
      })),
    },
    options: {
      maintainAspectRatio: false,
      animation: false,
      interaction: isPie ? {} : { mode: "index", intersect: false },
      plugins: { legend: { display: isPie || data.series.length > 1, position: "bottom", labels: { ...text, boxWidth: 12, boxHeight: 12 } } },
      scales: isPie ? {} : {
        x: { grid: { display: false }, border: { color: colours.grid }, ticks: text },
        y: { beginAtZero: kind === "bar", grid: { color: colours.grid }, border: { display: false }, ticks: { ...text, maxTicksLimit: 6, precision: isWhole ? 0 : undefined } },
      },
    },
  } as ChartConfiguration;
}

function markStyle(kind: ChartBlock["kind"], colour: string | string[], surface: string) {
  if (kind === "bar") return { backgroundColor: colour, maxBarThickness: 24, borderRadius: 4 };
  if (kind === "pie") return { backgroundColor: colour, borderColor: surface, borderWidth: 2 };
  return { borderColor: colour, backgroundColor: colour, borderWidth: 2, pointRadius: 0, pointHoverRadius: 5, pointHitRadius: 12 };
}
