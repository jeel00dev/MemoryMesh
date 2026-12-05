import "@fontsource-variable/inter/opsz.css";
import "@fontsource-variable/jetbrains-mono";
import "./styles/tokens.css";
import "./styles/app.css";

import { Tooltip } from "radix-ui";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { MeshProvider } from "./lib/mesh";
import { ToastProvider } from "./ui/kit";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Tooltip.Provider delayDuration={250} skipDelayDuration={150}>
      <ToastProvider>
        <MeshProvider>
          <App />
        </MeshProvider>
      </ToastProvider>
    </Tooltip.Provider>
  </StrictMode>,
);
