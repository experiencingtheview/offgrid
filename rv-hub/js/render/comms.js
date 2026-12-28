// Communications panel: links, check-ins and the local outbox.
import { $ } from "../dom.js";
import { LINK_LABELS } from "../state.js";
import {
  makeElement,
  setPill,
  setText,
} from "./helpers.js";

function signalBars(quality) {
  const wrap = makeElement("span", "signal");
  wrap.setAttribute("aria-hidden", "true");
  for (let index = 1; index <= 4; index += 1) {
    const bar = document.createElement("i");
    if (index <= quality) bar.className = "on";
    wrap.append(bar);
  }
  return wrap;
}

export function renderComms(state, derived) {
  const list = $("link-list");
  list.replaceChildren();
  for (const [key, label] of Object.entries(LINK_LABELS)) {
    const link = state.comms.links[key];
    const row = makeElement(
      "div",
      `link-row${state.comms.primary === key ? " is-primary" : ""}`,
    );
    const name = makeElement("div", "link-name");
    name.append(makeElement("strong", "", label));
    if (state.comms.primary === key) name.append(makeElement("span", "primary-tag", "PRIMARY"));
    row.append(name, signalBars(link.quality));
    row.append(
      makeElement(
        "span",
        `link-state ${link.online ? "is-online" : "is-offline"}`,
        link.online
          ? `Online · Q${link.quality}${link.dataGb > 0 ? ` · ${link.dataGb.toFixed(1)} GB` : ""}`
          : `Offline${link.dataGb > 0 ? ` · ${link.dataGb.toFixed(1)} GB` : ""}`,
      ),
    );
    list.append(row);
  }
  setPill(
    "comms-pill",
    derived.primaryOnline ? "Primary online" : "Primary offline",
    derived.primaryOnline ? "good" : "danger",
  );
  const select = $("primary-link");
  select.value = state.comms.primary;
  const last = state.comms.checkins[0];
  if (last) {
    const when = new Date(last.at);
    setText(
      "checkin-status",
      `Last check-in ${Number.isNaN(when.valueOf()) ? "recorded" : when.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}`,
    );
  } else {
    setText("checkin-status", "No check-ins yet");
  }
  const outbox = $("outbox-list");
  const outboxSignature = JSON.stringify(
    state.comms.outbox.map((item) => [item.id, item.to || "", item.channel || "", item.text || ""]),
  );
  const outboxHasChildren = (outbox.childNodes?.length ?? outbox.children?.length ?? 0) > 0;
  if (outboxHasChildren && outbox.dataset?.outboxSignature === outboxSignature) return;
  outbox.replaceChildren();
  if (outbox.dataset) outbox.dataset.outboxSignature = outboxSignature;
  if (!state.comms.outbox.length) {
    outbox.append(makeElement("p", "outbox-empty", "No local drafts."));
  } else {
    for (const item of state.comms.outbox) {
      const row = makeElement("div", "outbox-item");
      const copy = document.createElement("div");
      copy.append(
        makeElement(
          "strong",
          "",
          `${item.to || "Unaddressed"} · ${LINK_LABELS[item.channel]}`,
        ),
      );
      copy.append(makeElement("p", "", item.text));
      const remove = makeElement("button", "button-quiet", "Delete");
      remove.type = "button";
      remove.dataset.action = "delete-message";
      remove.dataset.id = String(item.id);
      remove.dataset.focusKey = `outbox-${item.id}`;
      row.append(copy, remove);
      outbox.append(row);
    }
  }
}
