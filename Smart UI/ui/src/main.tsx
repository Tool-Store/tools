import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { openFromLink, openFromWebsite } from "./connection";
import { SharedApp } from "./SharedApp";
import { SmartApp } from "./SmartApp";
import "./styles.css";

const isFramed = window.parent !== window;
// Chat apps and the website both show this page in a frame; only the website adds this ending.
const isOnWebsite = isFramed && location.hash === "#website";
const token = isFramed ? undefined : location.pathname.match(/^\/apps\/([\w-]+)$/)?.[1];
const openLink = () => openFromLink(token!);

// The website has only a light look.
if (isOnWebsite) document.documentElement.style.colorScheme = "light";

function page() {
  if (isOnWebsite) return <SharedApp open={openFromWebsite} showsWarning={false} />;
  return token ? <SharedApp open={openLink} showsWarning /> : <SmartApp />;
}

createRoot(document.getElementById("root")!).render(<StrictMode>{page()}</StrictMode>);
