import { useState } from "react";
import type { EntriesBlock, InputBlock } from "./app-view";
import { StatusLine } from "./Blocks";
import { display, type Entry, type Value } from "./formulas";
import { useSmartAppState } from "./useSmartApp";

const EXPORT = "export";

type EntriesProps = { title: string; view: EntriesBlock["view"]; groupBy: string | null };

export function Entries({ title, view, groupBy }: EntriesProps) {
  const { responses, inputs, reset, canManage, status } = useSmartAppState();
  const group = inputs.find((field) => field.id === groupBy);
  return (
    <>
      <header className="entries-title">
        <h2>{title}</h2>
        <span className="count">{responses.length}</span>
      </header>
      {responses.length === 0 && <p className="words note">Nothing here yet. The first entry will show up here.</p>}
      {responses.length > 0 && view === "table" && <EntryTable />}
      {responses.length > 0 && view === "list" && <EntryList entries={responses} fields={inputs} />}
      {view === "board" && group && <Board group={group} />}
      {canManage && responses.length > 0 && (
        <div className="entries-tools">
          <ExportButton />
          <Confirm label="Reset list" question={`Remove ${responses.length === 1 ? "the 1 entry" : `all ${responses.length} entries`}? This can't be undone.`} onConfirm={reset} />
        </div>
      )}
      {status?.button === EXPORT && <StatusLine />}
    </>
  );
}

function ExportButton() {
  const { exportEntries, canSaveFiles, busy } = useSmartAppState();
  return (
    <button type="button" className="quiet" disabled={busy} onClick={() => exportEntries(EXPORT)}>
      {canSaveFiles ? "Download entries" : "Copy entries"}
    </button>
  );
}

function EntryList({ entries, fields }: { entries: Entry[]; fields: InputBlock[] }) {
  return (
    <ol className="entries">
      {entries.map((entry) => <EntryItem key={entry.id} entry={entry} fields={fields} />)}
    </ol>
  );
}

function EntryItem({ entry, fields }: { entry: Entry; fields: InputBlock[] }) {
  const { changeEntry, busy, canManage } = useSmartAppState();
  const switches = fields.filter((field) => field.input_type === "switch");
  const [first, ...rest] = fields.filter((field) => field.input_type !== "switch" && field.id in entry.answers);
  const isDone = switches.length === 1 && entry.answers[switches[0].id] === true;
  return (
    <li className={isDone ? "entry done" : "entry"}>
      {first && <strong>{display(entry.answers[first.id])}</strong>}
      {rest.length > 0 && (
        <div className="answers">
          {rest.map((field) => <Answer key={field.id} field={field} value={entry.answers[field.id]} />)}
        </div>
      )}
      <div className="entry-foot">
        {switches.map((field) => (
          <label key={field.id} className="tick">
            <input
              type="checkbox"
              disabled={busy || !canManage}
              checked={entry.answers[field.id] === true}
              onChange={(event) => changeEntry(entry, { [field.id]: event.target.checked })}
            />
            <span>{field.label}</span>
          </label>
        ))}
        <EntryActions entry={entry} />
      </div>
    </li>
  );
}

function Answer({ field, value }: { field: InputBlock; value: Value }) {
  // A picked option or a row of stars explains itself, so its label is only read out.
  if (field.options.length > 0) {
    const picked = Array.isArray(value) ? value : [display(value)];
    return <span><span className="hidden-text">{field.label}: </span>{picked.map((option) => <span key={option} className="tag">{option}</span>)}</span>;
  }
  if (field.input_type === "rating") {
    return (
      <span>
        <span className="hidden-text">{field.label}: {display(value)}</span>
        <span className="given-stars" aria-hidden="true">{"★".repeat(Number(value))}</span>
      </span>
    );
  }
  return <span>{field.label}: {display(value)}</span>;
}

function EntryActions({ entry }: { entry: Entry }) {
  const { startEditing, removeEntry, canManage } = useSmartAppState();
  if (!canManage) return null;
  return (
    <div className="entry-actions">
      <button type="button" className="link" onClick={() => startEditing(entry)}>Edit</button>
      <Confirm label="Remove" question="Remove this entry?" onConfirm={() => removeEntry(entry)} isLink />
    </div>
  );
}

function EntryTable() {
  const { responses, inputs } = useSmartAppState();
  return (
    <div className="table-scroll" tabIndex={0} role="region" aria-label="Saved entries">
      <table>
        <thead>
          <tr>
            {inputs.map((field) => <th key={field.id} scope="col">{field.label}</th>)}
            <th scope="col"><span className="hidden-text">Actions</span></th>
          </tr>
        </thead>
        <tbody>
          {responses.map((entry) => (
            <tr key={entry.id}>
              {inputs.map(({ id }) => {
                const answer = entry.answers[id];
                return <td key={id} className={typeof answer === "number" ? "number" : ""}>{answer === undefined ? "" : display(answer)}</td>;
              })}
              <td><EntryActions entry={entry} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Board({ group }: { group: InputBlock }) {
  const { responses, inputs, changeEntry, busy, canManage } = useSmartAppState();
  const fields = inputs.filter((field) => field.id !== group.id);
  return (
    <div className="board" tabIndex={0} role="region" aria-label={group.label}>
      {group.options.map((option) => {
        const entries = responses.filter((entry) => entry.answers[group.id] === option);
        return (
          <section key={option} className="lane">
            <h3>{option} <span>{entries.length}</span></h3>
            {entries.map((entry) => (
              <article key={entry.id}>
                <ol className="entries"><EntryItem entry={entry} fields={fields} /></ol>
                {canManage && (
                  <select
                    aria-label={`Move to another ${group.label}`}
                    value={option}
                    disabled={busy}
                    onChange={(event) => changeEntry(entry, { [group.id]: event.target.value })}
                  >
                    {group.options.map((other) => <option key={other}>{other}</option>)}
                  </select>
                )}
              </article>
            ))}
          </section>
        );
      })}
    </div>
  );
}

type ConfirmProps = { label: string; question: string; onConfirm: () => Promise<void>; isLink?: boolean };

function Confirm({ label, question, onConfirm, isLink = false }: ConfirmProps) {
  const [asking, setAsking] = useState(false);
  const { busy } = useSmartAppState();
  if (!asking) {
    return <button type="button" className={isLink ? "link" : "quiet"} onClick={() => setAsking(true)}>{label}</button>;
  }
  const confirm = async () => {
    await onConfirm();
    setAsking(false);
  };
  return (
    <div className="confirm" role="group" aria-label={question}>
      <p>{question}</p>
      <button type="button" className={isLink ? "link danger-text" : "quiet danger-text"} disabled={busy} onClick={confirm}>Remove</button>
      <button type="button" className={isLink ? "link" : "quiet"} disabled={busy} onClick={() => setAsking(false)}>Keep</button>
    </div>
  );
}
