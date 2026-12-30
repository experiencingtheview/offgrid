/* Full-screen kiosk behaviour for the Command Center page.
 *
 * Kiosk mode adds ?kiosk=1 to the local URL. This script asks the browser for
 * full screen and a screen wake lock. Leaving kiosk mode needs the owner PIN
 * or gesture, checked by the local Command Center and the Termux helper.
 */
(function () {
  "use strict";
  var params = new URLSearchParams(window.location.search || "");
  var kiosk = params.get("kiosk") === "1" || params.get("kiosk") === "true";
  if (!kiosk) return;

  document.documentElement.classList.add("offgrid-kiosk");
  document.body.classList.add("offgrid-kiosk");

  var hint = document.createElement("button");
  hint.type = "button";
  hint.className = "offgrid-kiosk-fullscreen-hint";
  hint.textContent = "Tap to lock full screen";
  hint.hidden = true;
  document.body.appendChild(hint);

  function goFullscreen() {
    var root = document.documentElement;
    if (document.fullscreenElement || !root.requestFullscreen) return;
    try {
      var result = root.requestFullscreen({ navigationUI: "hide" });
      if (result && typeof result.then === "function") {
        result.then(function () {
          hint.hidden = true;
        }).catch(function () {
          hint.hidden = false;
        });
      }
    } catch (error) {
      hint.hidden = false;
    }
  }

  var wakeLock = null;
  function keepAwake() {
    if (!navigator.wakeLock || typeof navigator.wakeLock.request !== "function") return;
    if (wakeLock) return;
    navigator.wakeLock.request("screen").then(function (sentinel) {
      wakeLock = sentinel;
      if (sentinel && typeof sentinel.addEventListener === "function") {
        sentinel.addEventListener("release", function () { wakeLock = null; });
      }
    }).catch(function () {});
  }

  hint.addEventListener("click", function (event) {
    event.stopPropagation();
    goFullscreen();
    keepAwake();
  });

  // Owner exit: tap the small corner control, then enter the owner PIN or gesture.
  var exitButton = document.createElement("button");
  exitButton.type = "button";
  exitButton.className = "offgrid-kiosk-exit-button";
  exitButton.textContent = "Owner exit";
  exitButton.setAttribute("aria-label", "Owner exit");
  document.body.appendChild(exitButton);

  var modal = document.createElement("div");
  modal.className = "offgrid-kiosk-exit-modal";
  modal.hidden = true;
  modal.setAttribute("role", "dialog");
  modal.setAttribute("aria-modal", "true");
  modal.setAttribute("aria-label", "Owner exit");
  var form = document.createElement("form");
  form.className = "offgrid-kiosk-exit-form";
  var title = document.createElement("h2");
  title.textContent = "Owner exit";
  var label = document.createElement("label");
  label.textContent = "Owner PIN or gesture";
  label.setAttribute("for", "offgrid-kiosk-exit-code");
  var input = document.createElement("input");
  input.type = "password";
  input.id = "offgrid-kiosk-exit-code";
  input.autocomplete = "off";
  input.spellcheck = false;
  input.placeholder = "PIN or up,up,down,tap";
  var message = document.createElement("p");
  message.className = "offgrid-kiosk-exit-message";
  message.setAttribute("role", "status");
  var submit = document.createElement("button");
  submit.type = "submit";
  submit.className = "button";
  submit.textContent = "Exit kiosk mode";
  var cancel = document.createElement("button");
  cancel.type = "button";
  cancel.className = "button";
  cancel.textContent = "Cancel";
  form.appendChild(title);
  form.appendChild(label);
  form.appendChild(input);
  form.appendChild(message);
  form.appendChild(submit);
  form.appendChild(cancel);
  modal.appendChild(form);
  document.body.appendChild(modal);

  function closeModal() {
    input.value = "";
    message.textContent = "";
    modal.hidden = true;
    exitButton.hidden = false;
  }
  exitButton.addEventListener("click", function () {
    exitButton.hidden = true;
    modal.hidden = false;
    message.textContent = "";
    input.focus();
  });
  cancel.addEventListener("click", closeModal);
  input.addEventListener("keydown", function (event) {
    if (event.key === "Escape") {
      event.preventDefault();
      closeModal();
    }
  });
  form.addEventListener("submit", function (event) {
    event.preventDefault();
    var code = input.value.trim();
    if (!code) {
      message.textContent = "Enter the owner PIN or gesture.";
      return;
    }
    var body = /^[0-9]+$/.test(code) ? { pin: code } : { gesture: code };
    submit.disabled = true;
    message.textContent = "Checking owner code...";
    fetch("/api/kiosk/exit", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    }).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (data) {
        return { ok: response.ok, data: data };
      });
    }).then(function (result) {
      submit.disabled = false;
      if (result.ok && result.data && result.data.ok) {
        message.textContent = "Owner code accepted. Kiosk mode is closing.";
        input.value = "";
        if (document.fullscreenElement && document.exitFullscreen) {
          document.exitFullscreen().catch(function () {});
        }
        return;
      }
      message.textContent = (result.data && result.data.error) || "Kiosk exit refused.";
    }).catch(function () {
      submit.disabled = false;
      message.textContent = "Could not reach the local Command Center. Try again.";
    });
  });

  goFullscreen();
  keepAwake();
  document.addEventListener("click", function () {
    goFullscreen();
    keepAwake();
  }, true);
  document.addEventListener("fullscreenchange", function () {
    if (!document.fullscreenElement && modal.hidden) hint.hidden = false;
  });
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible") {
      keepAwake();
      if (!document.fullscreenElement && modal.hidden) goFullscreen();
    }
  });
  document.addEventListener("contextmenu", function (event) {
    event.preventDefault();
  });
})();
