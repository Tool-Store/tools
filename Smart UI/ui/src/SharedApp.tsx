import { useEffect, useState } from "react";
import { errorMessage } from "./app-view";
import { AppPage } from "./AppPage";
import type { OpenedApp } from "./connection";

type SharedAppProps = {
  open: () => Promise<OpenedApp>;
  /** The website shows its own warning outside the frame, where an app can't imitate it. */
  showsWarning: boolean;
};

/** An app opened from a share link, outside any chat. */
export function SharedApp({ open, showsWarning }: SharedAppProps) {
  const [opened, setOpened] = useState<OpenedApp | null>(null);
  const [problem, setProblem] = useState("");

  useEffect(() => {
    open().then((app) => {
      document.title = app.view.recipe.title;
      setOpened(app);
    }, (reason) => setProblem(errorMessage(reason)));
  }, [open]);

  return (
    <div className={showsWarning ? "shared-page" : undefined}>
      {problem && <p className="notice error" role="alert">{problem}</p>}
      {opened && <AppPage connection={opened.connection} view={opened.view} />}
      {!problem && !opened && <p className="notice" role="status">Opening the app…</p>}
      {opened && showsWarning && <p className="note">Made by a Smart UI user. Never enter passwords or card details here.</p>}
    </div>
  );
}
