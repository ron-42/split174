import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Route, Routes } from "react-router";
import { Page, Shell } from "./components/Shell";
import { Empty } from "./components/States";
import { ApiError } from "./lib/api";
import { Client } from "./views/Client";
import { Demo } from "./views/Demo";
import { Evals } from "./views/Evals";
import { Invoices } from "./views/Invoices";
import { New } from "./views/New";
import { Ops } from "./views/Ops";
import { Report } from "./views/Report";
import { Result } from "./views/Result";
import { Review } from "./views/Review";
import { Run } from "./views/Run";

const queries = new QueryClient({
  defaultOptions: {
    queries: {
      // Trying again helps when the server is away, not when it said no.
      retry: (times, error) => times < 2 && (!(error instanceof ApiError) || error.status >= 500),
    },
  },
});

function NotFound() {
  return (
    <Page title="Page not found">
      <Empty title="There is nothing here">The address may have a typo, or the page moved.</Empty>
    </Page>
  );
}

export function App() {
  return (
    <QueryClientProvider client={queries}>
      <BrowserRouter>
        <Routes>
          <Route path="/s/:token" element={<main><Client /></main>} />
          <Route element={<Shell open />}>
            <Route path="/evals" element={<Evals />} />
            <Route path="/demo" element={<Demo />} />
          </Route>
          <Route element={<Shell />}>
            <Route path="/" element={<Invoices />} />
            <Route path="/new" element={<New />} />
            <Route path="/ops" element={<Ops />} />
            <Route path="/c/:id/report" element={<Report />} />
            <Route path="/c/:id/run" element={<Run />} />
            <Route path="/c/:id/review" element={<Review />} />
            <Route path="/c/:id" element={<Result />} />
            <Route path="*" element={<NotFound />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
