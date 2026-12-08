// The lazy WebGL chunk for SURF 3.2 only: echarts-gl's surface chart and its 3D grid, registered on the shared
// echarts core. Imported with import() from Surface3D, so no other page pays for it.
import { SurfaceChart } from "echarts-gl/charts";
import { Grid3DComponent } from "echarts-gl/components";

import { echarts } from "./echarts";

echarts.use([SurfaceChart, Grid3DComponent]);

export { echarts };
