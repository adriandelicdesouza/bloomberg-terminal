import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import "./theme/tokens.css";
import "./theme/preferences.css";

import { App } from "./App";
import { applyPrefs, loadPrefs } from "./pages/set/prefs";

applyPrefs(loadPrefs());

const root = document.getElementById("root");
if (root) {
  createRoot(root).render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
}
