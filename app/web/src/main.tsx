import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import "./theme/tokens.css";

import { App } from "./App";
import { applyTheme, loadPrefs } from "./pages/set/prefs";

applyTheme(loadPrefs().theme);

const root = document.getElementById("root");
if (root) {
  createRoot(root).render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
}
