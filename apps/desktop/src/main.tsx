import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createRoot } from "react-dom/client";

import { ErrorBoundary } from "./app/ErrorBoundary.js";
import { AppShell } from "./app/AppShell.js";
import { WindowFrame } from "./app/WindowFrame.js";
import { readWorkpageWindow, WorkpageWindow } from "./app/WorkpageWindow.js";
import "./styles.css";

window.addEventListener("vite:preloadError", (event) => {
  event.preventDefault();
  window.location.reload();
});

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      // Local SQLite + in-process collectors: cache, but never stale for long.
      staleTime: 5_000,
      refetchOnWindowFocus: false,
    },
  },
});

const container = document.getElementById("root");
if (!container) throw new Error("#root is missing from index.html");

const workpage = readWorkpageWindow();
createRoot(container).render(
  <ErrorBoundary scope="app">
    <QueryClientProvider client={queryClient}>
      {workpage ? <WorkpageWindow {...workpage} /> : <WindowFrame>
        <AppShell />
      </WindowFrame>}
    </QueryClientProvider>
  </ErrorBoundary>,
);
