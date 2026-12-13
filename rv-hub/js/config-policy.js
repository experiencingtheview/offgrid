// Shared startup policy for the hub and the read-only security check.
// Keep this module pure: no file, network or environment access.

export const PIN_RE = /^\d{4,12}$/;
export const MAX_AUTH_TOKEN_LENGTH = 512;

export function normalizeAuthCredential({ authToken = null, authPin = null } = {}) {
  const hasToken = authToken !== null && authToken !== undefined;
  const hasPin = authPin !== null && authPin !== undefined;
  if (hasToken && hasPin) {
    throw new Error("configure only one of authToken or authPin");
  }
  if (hasToken) {
    if (typeof authToken !== "string") {
      throw new Error("authToken must be a string");
    }
    if (authToken.length === 0) {
      throw new Error("authToken must not be empty");
    }
    if (authToken.length > MAX_AUTH_TOKEN_LENGTH) {
      throw new Error(`authToken must be at most ${MAX_AUTH_TOKEN_LENGTH} characters`);
    }
    if (/[\u0000-\u001f\u007f]/.test(authToken)) {
      throw new Error("authToken must not contain control characters");
    }
    if (authToken.trim() !== authToken) {
      throw new Error("authToken must not be blank or have surrounding whitespace");
    }
    return authToken;
  }
  if (hasPin) {
    const pin = String(authPin);
    if (!PIN_RE.test(pin)) {
      throw new Error("authPin must be 4 to 12 digits");
    }
    return pin;
  }
  return null;
}

export function parsePublicOrigin(value) {
  if (value === null || value === undefined || value === "") return null;
  if (typeof value !== "string") {
    throw new Error("publicOrigin must be an absolute http(s) origin");
  }
  let parsed;
  try {
    parsed = new URL(value);
  } catch {
    throw new Error("publicOrigin must be an absolute http(s) origin");
  }
  if (
    !["http:", "https:"].includes(parsed.protocol) ||
    parsed.username ||
    parsed.password ||
    parsed.pathname !== "/" ||
    parsed.search ||
    parsed.hash
  ) {
    throw new Error("publicOrigin must be an absolute http(s) origin without a path");
  }
  return {
    origin: parsed.origin,
    host: parsed.host.toLowerCase(),
    protocol: parsed.protocol,
  };
}

export function isAllowedBindHost(host) {
  return host === "127.0.0.1" || host === "::1" || host === "localhost";
}
