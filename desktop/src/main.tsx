import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import { ThemeProvider, initializeTheme } from "./lib/theme";
import "./styles/index.css";

const initialTheme = initializeTheme();

ReactDOM.createRoot(document.getElementById("root") as HTMLElement).render(
  <React.StrictMode>
    <ThemeProvider initialTheme={initialTheme}>
      <App />
    </ThemeProvider>
  </React.StrictMode>,
);
