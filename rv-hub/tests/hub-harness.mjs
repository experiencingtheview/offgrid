import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createHub } from "../server.mjs";

async function listen(server) {
  return new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      server.off("error", reject);
      resolve(server.address().port);
    });
  });
}

async function startHub({
  tickMs = 0,
  authToken = null,
  authPin = null,
  publicOrigin = null,
  trustProxy = false,
  ...options
} = {}) {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-"));
  let hub = null;
  try {
    hub = await createHub({
      dataDir: dir,
      tickMs,
      authToken,
      authPin,
      publicOrigin,
      trustProxy,
      ...options,
    });
    const port = await listen(hub.server);
    return {
      hub,
      dir,
      port,
      base: `http://127.0.0.1:${port}`,
      close: () => hub.close(),
    };
  } catch (error) {
    if (hub) await hub.close().catch(() => {});
    await rm(dir, { recursive: true, force: true }).catch(() => {});
    throw error;
  }
}

export async function withHub(options, run) {
  if (typeof options === "function") {
    run = options;
    options = {};
  }
  const app = await startHub(options);
  let failure = null;
  try {
    await run(app);
  } catch (error) {
    failure = error;
    throw error;
  } finally {
    let cleanupError = null;
    try {
      await app.close();
    } catch (error) {
      cleanupError = error;
    }
    try {
      await rm(app.dir, { recursive: true, force: true });
    } catch (error) {
      cleanupError ??= error;
    }
    if (cleanupError) {
      if (!failure) throw cleanupError;
      console.error("hub harness cleanup failed:", cleanupError);
    }
  }
}
