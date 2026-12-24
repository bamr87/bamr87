// graphology-layout-forceatlas2 types its entry point only. These are three
// files it publishes beside it, the ones the entry point is itself built from:
// graphExplore.ts runs the layout one iteration at a time, which the entry
// point's `assign` cannot do without starting the layout's memory again.
declare module 'graphology-layout-forceatlas2/iterate' {
  import type { ForceAtlas2Settings } from 'graphology-layout-forceatlas2';
  /** One iteration, in place, on the matrices `helpers.graphToByteArrays` built. */
  const iterate: (
    settings: Required<ForceAtlas2Settings>,
    nodes: Float32Array,
    edges: Float32Array
  ) => unknown;
  export default iterate;
}

declare module 'graphology-layout-forceatlas2/helpers' {
  import type Graph from 'graphology-types';
  const helpers: {
    /** The graph as the layout's two arrays: ten numbers a node (x and y first), three an edge. */
    graphToByteArrays(
      graph: Graph,
      getEdgeWeight: () => number
    ): { nodes: Float32Array; edges: Float32Array };
  };
  export default helpers;
}

declare module 'graphology-layout-forceatlas2/defaults' {
  import type { ForceAtlas2Settings } from 'graphology-layout-forceatlas2';
  const defaults: Required<ForceAtlas2Settings>;
  export default defaults;
}
