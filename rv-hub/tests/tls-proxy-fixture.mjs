import { execFile } from "node:child_process";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { request as httpRequest } from "node:http";
import { createServer as createHttpsServer, request as httpsRequest } from "node:https";
import { tmpdir } from "node:os";
import { join } from "node:path";

const DEFAULT_CLIENT_IP = "198.51.100.10";

function run(command, args) {
  return new Promise((resolve, reject) => {
    execFile(command, args, { windowsHide: true }, (error, stdout, stderr) => {
      if (error) {
        error.stderr = stderr;
        reject(error);
      } else {
        resolve(stdout);
      }
    });
  });
}

async function makeCertificate(dir, publicHost) {
  const keyPath = join(dir, "tls-key.pem");
  const certPath = join(dir, "tls-cert.pem");
  await run("openssl", [
    "req",
    "-x509",
    "-newkey",
    "rsa:2048",
    "-sha256",
    "-nodes",
    "-days",
    "1",
    "-keyout",
    keyPath,
    "-out",
    certPath,
    "-subj",
    `/CN=${publicHost}`,
    "-addext",
    `subjectAltName=DNS:${publicHost},DNS:localhost,IP:127.0.0.1`,
  ]);
  return {
    key: await readFile(keyPath),
    cert: await readFile(certPath),
  };
}

function createProxy(certificate, defaultClientIp) {
  let targetPort = null;
  const proxy = createHttpsServer(
    { key: certificate.key, cert: certificate.cert },
    (req, res) => {
      if (!targetPort) {
        res.writeHead(503);
        res.end("hub not ready");
        return;
      }
      const headers = {
        ...req.headers,
        "x-forwarded-for": String(
          req.headers["x-test-client-ip"] || defaultClientIp,
        ),
        "x-forwarded-proto": "https",
      };
      delete headers["x-test-client-ip"];
      const upstream = httpRequest(
        {
          hostname: "127.0.0.1",
          port: targetPort,
          method: req.method,
          path: req.url,
          headers,
        },
        (upstreamResponse) => {
          res.writeHead(upstreamResponse.statusCode || 502, upstreamResponse.headers);
          upstreamResponse.pipe(res);
        },
      );
      upstream.on("error", (error) => {
        if (!res.headersSent) res.writeHead(502);
        res.end(`proxy error: ${error.message}`);
      });
      req.pipe(upstream);
    },
  );
  proxy.on("clientError", (_error, socket) => {
    socket.end("HTTP/1.1 400 Bad Request\r\n\r\n");
  });
  return {
    proxy,
    setTarget(port) {
      targetPort = port;
    },
  };
}

function listen(server) {
  return new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      server.off("error", reject);
      resolve(server.address().port);
    });
  });
}

async function closeProxy(proxy) {
  if (!proxy || !proxy.listening) return;
  proxy.closeAllConnections?.();
  await new Promise((resolve) => proxy.close(resolve));
}

function proxyRequest(
  port,
  {
    path,
    method = "GET",
    headers = {},
    body = null,
    forwardedFor = DEFAULT_CLIENT_IP,
    publicHost,
  } = {},
) {
  return new Promise((resolve, reject) => {
    const req = httpsRequest(
      {
        hostname: "127.0.0.1",
        port,
        path,
        method,
        headers: {
          host: publicHost,
          ...headers,
          "x-test-client-ip": forwardedFor,
        },
        rejectUnauthorized: false,
        servername: publicHost.split(":")[0],
      },
      (res) => {
        let responseBody = "";
        res.setEncoding("utf8");
        res.on("data", (chunk) => {
          responseBody += chunk;
        });
        res.on("end", () => resolve({ status: res.statusCode, body: responseBody }));
      },
    );
    req.on("error", reject);
    req.end(body);
  });
}

async function startTlsProxy({
  publicHost = "hub.example.test",
  defaultClientIp = DEFAULT_CLIENT_IP,
} = {}) {
  const dir = await mkdtemp(join(tmpdir(), "rv-hub-tls-proxy-"));
  let proxy = null;
  try {
    const certificate = await makeCertificate(dir, publicHost);
    const state = createProxy(certificate, defaultClientIp);
    proxy = state.proxy;
    const port = await listen(proxy);
    const hostHeader = `${publicHost}:${port}`;
    return {
      port,
      publicHost: hostHeader,
      publicOrigin: `https://${hostHeader}`,
      setTarget(targetPort) {
        state.setTarget(targetPort);
      },
      request(options = {}) {
        return proxyRequest(port, { publicHost: hostHeader, ...options });
      },
      close: async () => {
        await closeProxy(proxy);
        await rm(dir, { recursive: true, force: true });
      },
    };
  } catch (error) {
    await closeProxy(proxy).catch(() => {});
    await rm(dir, { recursive: true, force: true }).catch(() => {});
    throw error;
  }
}

export async function withTlsProxy(options, run) {
  if (typeof options === "function") {
    run = options;
    options = {};
  }
  const proxy = await startTlsProxy(options);
  let failure = null;
  try {
    await run(proxy);
  } catch (error) {
    failure = error;
    throw error;
  } finally {
    let cleanupError = null;
    try {
      await proxy.close();
    } catch (error) {
      cleanupError = error;
    }
    if (cleanupError) {
      if (!failure) throw cleanupError;
      console.error("TLS proxy fixture cleanup failed:", cleanupError);
    }
  }
}
