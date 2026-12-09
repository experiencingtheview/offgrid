// CPU sample statistics for the portable-download benchmark.
//
// A single OS or GC spike must not decide a release, but a sustained CPU
// overage must.  The median ignores isolated spikes and still rises when most
// requests lose the reserve.

export function median(values) {
  if (!values.length) {
    throw new Error("at least one CPU sample is required");
  }
  const ordered = [...values].sort((left, right) => left - right);
  const middle = Math.floor(ordered.length / 2);
  return ordered.length % 2 === 0
    ? (ordered[middle - 1] + ordered[middle]) / 2
    : ordered[middle];
}

export function cpuGate(values, maxCpuMs) {
  const measured = median(values);
  return {
    ok: measured < maxCpuMs,
    measuredCpuMs: measured,
    fastestCpuMs: Math.min(...values),
    slowestCpuMs: Math.max(...values),
  };
}
