// Load an in-process controller adapter without changing the hub server.
// The module is trusted local code selected by the operator, not browser input.
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { AdapterError, assertAdapter } from "./adapter.js";

export async function loadAdapterFromModule(
  specifier,
  { baseDir = process.cwd() } = {},
) {
  if (typeof specifier !== "string" || specifier.trim().length === 0) {
    throw new AdapterError("adapter module path is empty");
  }
  const target = specifier.startsWith("file:")
    ? specifier
    : pathToFileURL(resolve(baseDir, specifier)).href;
  let module;
  try {
    module = await import(target);
  } catch (error) {
    throw new AdapterError(
      `adapter module could not be loaded: ${error instanceof Error ? error.message : String(error)}`,
    );
  }
  const factory = module.createAdapter || module.default;
  if (typeof factory !== "function") {
    throw new AdapterError(
      "adapter module must export createAdapter() or a default factory",
    );
  }
  return assertAdapter(await factory());
}
