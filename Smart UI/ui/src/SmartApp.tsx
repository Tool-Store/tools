import { useApp, useHostStyles } from "@modelcontextprotocol/ext-apps/react";
import { useMemo, useState } from "react";
import { type AppView, errorMessage, readView } from "./app-view";
import { AppPage } from "./AppPage";
import { chatConnection, mergedToolName } from "./connection";

/** An app shown inside a chat. */
export function SmartApp() {
  const [view, setView] = useState<AppView | null>(null);
  const [problem, setProblem] = useState("");
  const [mergedTool, setMergedTool] = useState<string | null>(null);
  const [isTextOnly, setIsTextOnly] = useState(false);

  const { app, error } = useApp({
    appInfo: { name: "Smart UI", version: "1.0.0" },
    capabilities: {},
    onAppCreated: (created) => {
      created.ontoolresult = async (result) => {
        // Through Tool Store this page also opens for answers without an app, such as a list; the chat has their text.
        const textOnly = !result.isError && !result.structuredContent;
        setIsTextOnly(textOnly);
        if (textOnly) return;
        const toolName = mergedToolName(result);
        setMergedTool(toolName);
        let shown: AppView | null = null;
        try {
          shown = readView(result);
          // A reopened chat replays its old result, so show what is saved now instead.
          shown = await chatConnection(created, toolName).change("open_app", { app_id: shown.app_id });
        } catch (reason) {
          setProblem(errorMessage(reason));
        }
        setView(shown);
      };
    },
  });
  const connection = useMemo(() => app && chatConnection(app, mergedTool), [app, mergedTool]);
  useHostStyles(app, app?.getHostContext());

  if (isTextOnly) return null;
  const message = error?.message ?? problem;
  return (
    <>
      {message && <p className="notice error" role="alert">{message}</p>}
      {connection && view && <AppPage key={view.app_id} connection={connection} view={view} />}
      {!message && !view && <p className="notice" role="status">Opening your app…</p>}
    </>
  );
}
