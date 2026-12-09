// echarts-gl ships no types for its tree-shakable entry points; only these installers are used (echarts-gl.ts).
declare module "echarts-gl/charts" {
  import type { EChartsExtensionInstaller } from "echarts/core";
  export const SurfaceChart: EChartsExtensionInstaller;
  export const Line3DChart: EChartsExtensionInstaller;
  export const Scatter3DChart: EChartsExtensionInstaller;
}
declare module "echarts-gl/components" {
  import type { EChartsExtensionInstaller } from "echarts/core";
  export const Grid3DComponent: EChartsExtensionInstaller;
}
