import type { CallToolResult } from "@modelcontextprotocol/client";
import type { App } from "@modelcontextprotocol/ext-apps";
import { type AppView, readView } from "./app-view";

type Args = Record<string, unknown>;

/** How the page reaches Smart UI: through the chat app, or straight from a share link. */
export type Connection = {
  change: (tool: string, args: Args) => Promise<AppView>;
  remember: (args: Args) => Promise<void>;
  /** False when the chat app refuses. */
  openLink: (url: string) => Promise<boolean>;
  sendToChat: ((text: string) => Promise<boolean>) | null;
  /** Null when the chat app can't save files. */
  saveFile: ((name: string, text: string) => Promise<boolean>) | null;
};

/** Tool Store shows all functions as one tool and says its name here; the tool itself doesn't send it. */
export function mergedToolName(result: CallToolResult): string | null {
  const name = result._meta?.["toolstore/toolName"];
  return typeof name === "string" ? name : null;
}

export function chatConnection(app: App, mergedTool: string | null): Connection {
  const call = (name: string, args: Args) => {
    const request = mergedTool ? { name: mergedTool, arguments: { ...args, function: name } } : { name, arguments: args };
    return app.callServerTool(request).catch(unreachable);
  };
  return {
    change: async (tool, args) => readView(await call(tool, args)),
    remember: async (args) => {
      const result = await call("save_values", args);
      if (result.isError) readView(result);
    },
    openLink: async (url) => !(await app.openLink({ url })).isError,
    sendToChat: async (text) => !(await app.sendMessage({ role: "user", content: [{ type: "text", text }] })).isError,
    saveFile: app.getHostCapabilities()?.downloadFile ? (name, text) => saveFile(app, name, text) : null,
  };
}

async function saveFile(app: App, name: string, text: string): Promise<boolean> {
  const resource = { uri: `file:///${encodeURIComponent(name)}`, mimeType: "text/csv", text };
  return !(await app.downloadFile({ contents: [{ type: "resource", resource }] })).isError;
}

export type OpenedApp = { view: AppView; connection: Connection };

/** A visitor can only add entries; what they change on the page stays on the page. */
function visitorConnection(addEntry: (answers: unknown) => Promise<AppView>): Connection {
  return {
    change: (_tool, { answers }) => addEntry(answers),
    remember: async () => {},
    openLink: async (url) => {
      if (!url.startsWith("https://")) return false;
      window.open(url, "_blank", "noopener,noreferrer");
      return true;
    },
    sendToChat: null,
    saveFile: null,
  };
}

/** An app opened from this server's own link, which local runs use. */
export async function openFromLink(token: string): Promise<OpenedApp> {
  const addEntry = (answers: unknown) => request(`/apps/${token}/entries`, { method: "POST", body: JSON.stringify(answers) });
  return { view: await request(`/apps/${token}/data`), connection: visitorConnection(addEntry) };
}

/**
 * An app shown inside the Tool Store website. The website locks this page in a frame without network access, so it
 * hands over the app and saves entries on the page's behalf.
 */
export function openFromWebsite(): Promise<OpenedApp> {
  return new Promise((resolve) => {
    window.addEventListener("message", function receive({ source, data, ports: [website] }) {
      if (source !== window.parent || data?.type !== "smart-ui/open" || !website) return;
      window.removeEventListener("message", receive);
      new ResizeObserver(() => website.postMessage({ type: "height", height: document.documentElement.offsetHeight })).observe(document.body);
      resolve({ view: data.view, connection: visitorConnection((answers) => askWebsite(website, answers)) });
    });
    window.parent.postMessage({ type: "smart-ui/ready" }, "*");
  });
}

function askWebsite(website: MessagePort, answers: unknown): Promise<AppView> {
  return new Promise((resolve, reject) => {
    // The page does one thing at a time, so the next message is the answer to this one.
    website.onmessage = ({ data }) => (data.view ? resolve(data.view) : reject(new Error(data.error)));
    website.postMessage({ type: "add-entry", answers });
  });
}

async function request(path: string, options?: RequestInit): Promise<AppView> {
  const response = await fetch(path, options).catch(unreachable);
  const body = await response.json().catch(unreachable);
  if (!response.ok) throw new Error(body.message);
  return body;
}

function unreachable(reason: unknown): never {
  console.error("Smart UI could not be reached", reason);
  throw new Error("Couldn't reach Smart UI. Check your connection and try again.");
}
