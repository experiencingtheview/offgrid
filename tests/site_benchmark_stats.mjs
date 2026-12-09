import { cpuGate, median } from "../scripts/benchmark_stats.mjs";

function check(condition, message) {
  if (!condition) {
    throw new Error(message);
  }
}

check(median([9, 7, 8]) === 8, "median of odd samples");
check(median([10, 7, 8, 9]) === 8.5, "median of even samples");

const noisyPass = cpuGate([7, 7, 7, 7, 7, 7, 7, 7, 7, 12], 8);
check(noisyPass.ok, "one noisy sample does not fail a stable run");
check(noisyPass.measuredCpuMs === 7, "median ignores the noisy sample");

const sustainedFail = cpuGate([9, 9, 9, 9, 9, 7, 7, 7, 7, 7], 8);
check(!sustainedFail.ok, "a sustained overage fails");
check(sustainedFail.measuredCpuMs === 8, "sustained median reaches the ceiling");

const exactCeiling = cpuGate([8], 8);
check(!exactCeiling.ok, "the ceiling is strict");

const below = cpuGate([7.7, 7.8, 7.9], 8);
check(below.ok, "stable samples below the ceiling pass");
check(below.fastestCpuMs === 7.7, "fastest sample is recorded");
check(below.slowestCpuMs === 7.9, "slowest sample is recorded");

console.log("benchmark statistics checks passed");
