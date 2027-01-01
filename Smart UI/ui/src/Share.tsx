import { useRef, useState } from "react";
import { StatusLine } from "./Blocks";
import { useSmartAppState } from "./useSmartApp";

const SHARE = "share";

/** Lets the owner make, replace or stop the app's link. */
export function Share() {
  const { isShared, shareLink, canSave, busy, status, share, stopSharing } = useSmartAppState();
  const [open, setOpen] = useState(false);
  const [showsEntries, setShowsEntries] = useState(false);
  const [emailsMe, setEmailsMe] = useState(false);
  const [copied, setCopied] = useState(false);
  const link = useRef<HTMLInputElement>(null);

  if (!open) return <button type="button" className="quiet" onClick={() => setOpen(true)}>Share</button>;

  const create = async () => {
    setCopied(false);
    await share({ visitors_see_entries: showsEntries, email_me: emailsMe }, SHARE);
  };
  const copy = async () => {
    link.current?.select();
    // Some chat apps block the clipboard; the link is then left selected to copy by hand.
    await navigator.clipboard.writeText(shareLink!).then(() => setCopied(true), () => setCopied(false));
  };
  return (
    <section className="card stack share" aria-label="Share this app">
      <p className="note">Anyone with the link can use this app{canSave ? " and add entries" : ""}. Only you can change or reset it.</p>
      {canSave && (
        <div>
          <label className="switch">
            <input type="checkbox" checked={showsEntries} onChange={(event) => setShowsEntries(event.target.checked)} />
            <span>Visitors can see everyone's entries</span>
          </label>
          <label className="switch">
            <input type="checkbox" checked={emailsMe} onChange={(event) => setEmailsMe(event.target.checked)} />
            <span>Email me about new entries, at most once an hour</span>
          </label>
        </div>
      )}
      {shareLink && (
        <div className="share-link">
          <input ref={link} readOnly value={shareLink} aria-label="Share link" onFocus={(event) => event.target.select()} />
          <button type="button" className="primary" onClick={copy}>{copied ? "Copied" : "Copy"}</button>
        </div>
      )}
      {isShared && <p className="note">This app is shared. A new link stops the old one.</p>}
      <div className="share-actions">
        <button type="button" className={shareLink ? "quiet" : "primary"} disabled={busy} onClick={create}>
          {isShared ? "Make a new link" : "Create link"}
        </button>
        {isShared && <button type="button" className="quiet" disabled={busy} onClick={() => stopSharing(SHARE)}>Stop sharing</button>}
        <button type="button" className="quiet" onClick={() => setOpen(false)}>Close</button>
      </div>
      {status?.button === SHARE && <StatusLine />}
    </section>
  );
}
