import { type KeyboardEvent, useRef } from "react";
import { type AppView, flatten } from "./app-view";
import { Blocks, StatusLine } from "./Blocks";
import type { Connection } from "./connection";
import { Entries } from "./Entries";
import { Share } from "./Share";
import { SmartAppContext, useSmartApp } from "./useSmartApp";

/** One opened app, in a chat or on its shared page. */
export function AppPage({ connection, view }: { connection: Connection; view: AppView }) {
  const form = useRef<HTMLFormElement>(null);
  const state = useSmartApp(connection, view, form);
  const { recipe, status, editing, canSave } = state;
  const placesEntries = flatten(recipe.blocks).some((block) => block.type === "entries");
  const hasSidePanel = canSave && !placesEntries && view.shows_entries;

  const pressFirstSaveButton = (event: KeyboardEvent<HTMLFormElement>) => {
    const isTyping = event.target instanceof HTMLInputElement && event.target.type !== "checkbox";
    if (event.key !== "Enter" || !isTyping) return;
    event.preventDefault();
    const button = flatten(recipe.blocks, state.isShown).find((block) => block.type === "button" && block.action === "save");
    if (button?.type === "button") void state.press(button);
  };

  return (
    <SmartAppContext value={state}>
      <main className={`smart-app ${hasSidePanel ? "with-panel" : ""}`} data-accent={recipe.accent}>
        <header className="title-bar">
          <h1>{recipe.title}</h1>
          {view.can_manage && <Share />}
        </header>
        <form ref={form} className="stack page" onKeyDown={pressFirstSaveButton}>
          {editing && (
            <div className="editing" role="status">
              <span>You're changing a saved entry.</span>
              <button type="button" className="link" onClick={state.stopEditing}>Cancel</button>
            </div>
          )}
          <Blocks blocks={recipe.blocks} />
          {status && !status.button && <StatusLine />}
        </form>
        {hasSidePanel && (
          <aside className="stack panel">
            <Entries title={recipe.responses_title} view="list" groupBy={null} />
          </aside>
        )}
      </main>
    </SmartAppContext>
  );
}
