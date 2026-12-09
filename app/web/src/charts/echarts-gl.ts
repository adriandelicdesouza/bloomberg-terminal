// The lazy WebGL chunk for SURF 3.2 only: echarts-gl's surface, line and scatter charts and its 3D grid, registered on the shared
// echarts core. Imported with import() from Surface3D, so no other page pays for it.
import { Line3DChart, Scatter3DChart, SurfaceChart } from "echarts-gl/charts";
import { Grid3DComponent } from "echarts-gl/components";

import { echarts } from "./echarts";

echarts.use([SurfaceChart, Line3DChart, Scatter3DChart, Grid3DComponent]);

export { echarts };
