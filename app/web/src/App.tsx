import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import "./codes";
import { Shell } from "./shell";

export function makeQueryClient(): QueryClient {
  return new QueryClient({ defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } } });
}

/** Root component: the shell (#117). Title bar and strips (#118) and pages land later. */
export function App({ client = makeQueryClient() }: { client?: QueryClient }) {
  return (
    <QueryClientProvider client={client}>
      <Shell />
    </QueryClientProvider>
  );
}
