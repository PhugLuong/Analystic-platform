import "@fontsource/be-vietnam-pro/400.css";
import "@fontsource/be-vietnam-pro/600.css";
import "@fontsource/be-vietnam-pro/700.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { Provider } from "react-redux";

import { App } from "./App";
import { store } from "./store";
import "./theme.css";

createRoot(document.getElementById("root")!).render(<StrictMode><Provider store={store}><App /></Provider></StrictMode>);
