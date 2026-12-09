import { useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import "./codes";
import { Chrome } from "./shell/Chrome";
import { Shell } from "./shell";

export function makeQueryClient(): QueryClient {
  return new QueryClient({ defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } } });
}

/** Root component: the shell (#117) with the title bar and strips (#118). */
export function App({ client }: { client?: QueryClient }) {
  // One cache for the life of the app. A default parameter would build a new client on every render.
  const [fallback] = useState(makeQueryClient);
  return (
    <QueryClientProvider client={client ?? fallback}>
      <Shell header={(route) => <Chrome route={route} />} />
    </QueryClientProvider>
  );
}
