import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import { StoreProvider } from "./state/store";
import { TeamProvider } from "./state/team";
import "./styles.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <StoreProvider>
      <TeamProvider>
        <App />
      </TeamProvider>
    </StoreProvider>
  </React.StrictMode>,
);
