import assert from "node:assert/strict";
import { evaluate, waitFor } from "./browser-cdp.mjs";

export async function unlockAndToggleShore(
  browser,
  { publicOrigin, publicHost, token },
) {
  const { cdp } = browser;
  const open = () =>
    evaluate(cdp, "Boolean(document.querySelector('#auth-dialog')?.open)");
  const text = (selector) =>
    evaluate(
      cdp,
      `document.querySelector(${JSON.stringify(selector)})?.textContent || ''`,
    );
  const submit = (value) =>
    evaluate(
      cdp,
      `(() => {
        const input = document.querySelector("#auth-token");
        input.value = ${JSON.stringify(value)};
        document.querySelector("#auth-form").requestSubmit();
        return true;
      })()`,
    );

  await cdp.send("Page.navigate", { url: publicOrigin });
  await waitFor("the auth dialog through the proxy", open);
  assert.equal(await evaluate(cdp, "location.protocol"), "https:");
  assert.equal(await evaluate(cdp, "location.host"), publicHost);
  await submit(token);
  await waitFor("the unlocked dashboard through the proxy", async () => !(await open()));
  await waitFor("the server transport through the proxy", async () => {
    return (await text("#transport-status")) === "Hub server · local";
  });

  await evaluate(cdp, `document.querySelector("#shore-toggle").click(); true`);
  await waitFor("the shore action through the proxy", async () => {
    return (await text("#shore-state")) === "Connected";
  });
}
