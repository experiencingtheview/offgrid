// Load site-worker.js in Node with its two build-time imports replaced.
// Both tests/site_worker_runtime.mjs and scripts/benchmark_site_download.mjs
// use this so a change to the Worker import shape has one owner.

import { readFile } from "node:fs/promises";

export async function loadWorker(pageHtml) {
  let source = await readFile(
    new URL("../site-worker.js", import.meta.url),
    "utf8",
  );
  source = source.replace(/\r\n?/g, "\n");
  source = source.replace(
    'import page from "./index.html";\nimport ciBadge from "./ci-badge/worker.js";\n',
    `const page = ${JSON.stringify(pageHtml)};\n` +
      'const ciBadge = { fetch: () => new Response("badge") };\n',
  );
  source = source.replace("export default {", "const worker = {");
  source += "\nexport default worker;\n";
  const moduleUrl =
    "data:text/javascript;base64," + Buffer.from(source).toString("base64");
  return (await import(moduleUrl)).default;
}
