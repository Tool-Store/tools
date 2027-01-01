import { createContext, type RefObject, useContext, useEffect, useMemo, useRef, useState } from "react";
import { type AppView, type Block, type ButtonBlock, errorMessage, flatten, type InputBlock, inputsIn } from "./app-view";
import type { Connection } from "./connection";
import { display, type Entry, evaluate, type Value } from "./formulas";
import { sheetFileName, toSheet } from "./sheet";

const REMEMBER_DELAY_MS = 500;

/** `button` is the label of the button that caused it, so the message can show right below. */
type Status = { kind: "saved" | "error"; text: string; button?: string } | null;
type Values = Record<string, Value>;

/** Everything the blocks need to draw themselves and react to people. */
export function useSmartApp(connection: Connection, first: AppView, form: RefObject<HTMLFormElement | null>) {
  const [view, setView] = useState(first);
  const { app_id, recipe, formulas, responses } = view;
  const blocks = useMemo(() => flatten(recipe.blocks), [recipe]);
  const inputs = useMemo(() => inputsIn(blocks), [blocks]);
  const canSave = blocks.some((block) => block.type === "button" && block.action === "save");

  const [values, setValues] = useState<Values>(() => ({ ...startValues(inputs), ...recipe.variables, ...first.values }));
  const [editing, setEditing] = useState<Entry | null>(null);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<Status>(null);

  const work = (source: string, at: Values = values) => evaluate(formulas[source], { values: at, entries: responses, entryCount: view.entry_count });
  const resolve = (value: number | string): Value => (typeof value === "string" ? work(value) : value);
  const fill = (template: string) => template.replace(/\{([^{}]*)\}/g, (_, source: string) => display(work(source.trim())));
  const isShown = (block: Block) => !block.show_if || Boolean(work(block.show_if));

  const remembered = JSON.stringify(rememberedValues(values, Object.keys(recipe.variables), canSave ? [] : inputs));
  const lastRemembered = useRef(remembered);
  useEffect(() => {
    if (remembered === lastRemembered.current) return;
    const timer = setTimeout(async () => {
      try {
        await connection.remember({ app_id, values: JSON.parse(remembered) });
        lastRemembered.current = remembered;
      } catch (reason) {
        setStatus({ kind: "error", text: `Your last change isn't saved. ${errorMessage(reason)}` });
      }
    }, REMEMBER_DELAY_MS);
    return () => clearTimeout(timer);
  }, [connection, app_id, remembered]);

  const change = async (tool: string, args: Record<string, unknown>) => {
    const next = await connection.change(tool, { app_id, ...args });
    setView(next);
    return next;
  };

  /** Runs one action at a time and shows how it went. */
  const attempt = async (action: () => Promise<void>, { button, done }: { button?: string; done?: string } = {}) => {
    setBusy(true);
    setStatus(null);
    try {
      await action();
      if (done) setStatus({ kind: "saved", text: done, button });
    } catch (reason) {
      setStatus({ kind: "error", text: errorMessage(reason), button });
    } finally {
      setBusy(false);
    }
  };

  const applySet = (button: ButtonBlock, base: Values) => {
    const changed = Object.entries(button.set).map(([name, value]) => [name, typeof value === "string" ? work(value) : value]);
    setValues({ ...base, ...Object.fromEntries(changed) });
  };

  const save = async (button: ButtonBlock) => {
    if (!form.current?.reportValidity()) return;
    const answers = Object.fromEntries(inputsIn(flatten(recipe.blocks, isShown)).map(({ id }) => [id, values[id]]));
    await attempt(async () => {
      if (editing) await change("update_response", { response_id: editing.id, answers });
      else await change("submit_response", { answers });
      setEditing(null);
      applySet(button, { ...values, ...startValues(inputs) });
    }, { button: button.label, done: "Saved." });
  };

  const press = async (button: ButtonBlock) => {
    if (busy) return;
    if (button.action === "save") return save(button);
    if (button.action === "set") return applySet(button, values);
    await attempt(async () => {
      const isDone = button.action === "open_link"
        ? await connection.openLink(button.link!)
        : await connection.sendToChat?.(fill(button.message!));
      requireAllowed(isDone);
    }, { button: button.label });
  };

  const exportEntries = (button: string) => {
    const { saveFile } = connection;
    return attempt(async () => {
      // Without the mark, Excel misreads letters outside English.
      if (saveFile) return requireAllowed(await saveFile(sheetFileName(recipe.title), `\uFEFF${toSheet(inputs, responses, ",")}`));
      const copied = navigator.clipboard.writeText(toSheet(inputs, responses, "\t"));
      requireAllowed(await copied.then(() => true, () => false));
    }, { button, done: saveFile ? "Downloaded." : "Copied. Paste it into a spreadsheet." });
  };

  return {
    recipe, inputs, responses, values, editing, busy, status, canSave,
    canManage: view.can_manage, isShared: view.is_shared, shareLink: view.share_link, hasChat: connection.sendToChat !== null,
    canSaveFiles: connection.saveFile !== null, exportEntries,
    resolve, fill, isShown, press,
    isTrue: (source: string) => Boolean(work(source)),
    setValue: (name: string, value: Value) => setValues((current) => ({ ...current, [name]: value })),
    startEditing: (entry: Entry) => {
      setEditing(entry);
      setStatus(null);
      setValues((current) => ({ ...current, ...startValues(inputs), ...entry.answers }));
      form.current?.scrollIntoView({ block: "nearest" });
    },
    stopEditing: () => {
      setEditing(null);
      setValues((current) => ({ ...current, ...startValues(inputs) }));
    },
    changeEntry: (entry: Entry, answers: Values) =>
      attempt(async () => void (await change("update_response", { response_id: entry.id, answers }))),
    removeEntry: (entry: Entry) =>
      attempt(async () => {
        await change("remove_response", { response_id: entry.id });
        if (editing?.id === entry.id) setEditing(null);
      }),
    share: (choices: { visitors_see_entries: boolean; email_me: boolean }, button: string) =>
      attempt(async () => void (await change("share_app", choices)), { button }),
    stopSharing: (button: string) =>
      attempt(async () => void (await change("stop_sharing", {})), { button, done: "The link no longer works." }),
    reset: () =>
      attempt(async () => {
        const next = await change("reset_app", {});
        setEditing(null);
        setValues({ ...startValues(inputs), ...next.recipe.variables });
      }),
  };
}

export type SmartAppState = ReturnType<typeof useSmartApp>;
export const SmartAppContext = createContext<SmartAppState | null>(null);

export function useSmartAppState(): SmartAppState {
  const state = useContext(SmartAppContext);
  if (!state) throw new Error("Blocks must be drawn inside a Smart UI app.");
  return state;
}

function requireAllowed(isAllowed: boolean | undefined): void {
  if (!isAllowed) throw new Error("This chat app didn't allow that.");
}

function startValues(inputs: InputBlock[]): Values {
  return Object.fromEntries(inputs.map((input) => [input.id, input.default ?? emptyValue(input)]));
}

function emptyValue({ input_type, min_value }: InputBlock): Value {
  if (input_type === "slider") return min_value ?? 0;
  if (input_type === "switch") return false;
  return input_type === "multi_choice" ? [] : "";
}

function rememberedValues(values: Values, variables: string[], inputs: InputBlock[]): Values {
  return Object.fromEntries([...variables, ...inputs.map(({ id }) => id)].map((name) => [name, values[name]]));
}
