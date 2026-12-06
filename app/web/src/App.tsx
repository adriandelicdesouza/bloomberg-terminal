import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

export function makeQueryClient(): QueryClient {
  return new QueryClient({ defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } } });
}

/** Root component. The shell (#117), title bar (#118) and pages land in later issues. */
export function App({ client = makeQueryClient() }: { client?: QueryClient }) {
  return (
    <QueryClientProvider client={client}>
      <main className="terminal" data-testid="terminal">
        <p>Terminal</p>
      </main>
    </QueryClientProvider>
  );
}
