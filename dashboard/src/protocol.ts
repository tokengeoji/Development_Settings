export type Snapshot = { at: number; sections: Record<string, string[]> }
declare module 'orca' {
  interface PluginRequests {
    snapshot: { output: Snapshot }
  }
}
