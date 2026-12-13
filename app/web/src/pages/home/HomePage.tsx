// HOME: a grid of modules (modules.tsx). Each module loads its own endpoint, so one slow or failing
// module never holds up the others. Refreshing is per module.
import { Panel } from "../../design";
import { HeatPage } from "../heat/HeatPage";
import { loadedState, useLoaded } from "../shared/apiData";
import { HOME_MODULES, type HomeModule } from "./modules";

/** HEAT, the S&P 500 heatmap, embedded as the first HOME panel. It reuses the HEAT page component. */
function HeatCard() {
  return (
    <Panel title="HEAT · S&P 500" state={{ kind: "default" }} flex="1 1 100%">
      <div style={{ height: 560 }}>
        <HeatPage embedded />
      </div>
    </Panel>
  );
}

function ModuleCard({ module }: { module: HomeModule }) {
  const q = useLoaded<unknown>(["home", module.key], module.url, module.staleTime, module.refetchInterval);
  const state = loadedState(q);
  return (
    <Panel title={module.title} state={state} flex="1 1 360px">
      {q.data?.kind === "ok" && module.render(q.data.data)}
    </Panel>
  );
}

export default function HomePage() {
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: "8px", padding: "0 8px 8px", alignItems: "flex-start" }}>
      <HeatCard />
      {HOME_MODULES.map((m) => (
        <ModuleCard key={m.key} module={m} />
      ))}
    </div>
  );
}
