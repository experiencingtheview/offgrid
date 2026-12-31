"""Elder Tech Translator: big-button, plain-language, voice-first tech help.

This tool explains common technology words in short, plain sentences. The
local HTML page uses large text and large buttons, works offline, has no
external scripts or links, and uses only the device's own browser speech
engine when one exists. Otherwise it shows the words on screen. The CLI can
also speak a translation with the existing local voice engine and says plainly
when no voice is installed.
"""

from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from . import round10_common as common
from . import safety_cards
from . import voice

GLOSSARY: List[Dict[str, Any]] = [
    {"id": "wifi", "term": "Wi-Fi", "keys": ["wi-fi", "wifi", "wireless"], "plain": "Wi-Fi is a wireless connection between your device and a box at home. It lets the device use the internet without a cable.", "steps": ["Open Settings on your device.", "Tap Wi-Fi and choose the name of your home network."]},
    {"id": "password", "term": "Password", "keys": ["password", "passcode", "log in", "login", "sign in"], "plain": "A password is a secret word that locks your account. Never share it with anyone who calls, texts, or emails you.", "steps": ["Type your password only on the official app or website.", "If someone asks for your password, say no and hang up. Tell a person you trust."], "safety": True},
    {"id": "update", "term": "Update", "keys": ["update", "upgrade", "new version"], "plain": "An update is a newer version of an app or program. It often fixes problems and adds protection.", "steps": ["Open the app store or Settings.", "Choose Updates and install the one you want.", "Keep the device plugged in during the update."]},
    {"id": "cloud", "term": "The cloud", "keys": ["cloud", "icloud", "google drive", "online storage"], "plain": "The cloud means computers owned by a company that store your files or photos somewhere else. It needs the internet.", "steps": ["Check whether the app saves on your device or in the cloud.", "Do not put private papers in the cloud unless you choose to."]},
    {"id": "account", "term": "Account", "keys": ["account", "profile", "username"], "plain": "An account is your personal space in an app or website. It has a name and usually a password.", "steps": ["Use a password that is hard to guess.", "Do not reuse the same password everywhere."]},
    {"id": "link", "term": "Link", "keys": ["link", "website address", "url"], "plain": "A link is a word or picture you tap to open a page. A bad link can lead to a scam.", "steps": ["Only tap links from a person or company you trust.", "If a link looks strange, close it and open the official app instead."], "safety": True},
    {"id": "qr_code", "term": "QR code", "keys": ["qr", "qr code", "square code"], "plain": "A QR code is a square pattern of black and white blocks. A phone camera can read it to open a page or add a contact.", "steps": ["Open your phone camera and point it at the code.", "Check the address on screen before you tap to open it."]},
    {"id": "app", "term": "App", "keys": ["app", "application", "program"], "plain": "An app is a program on a phone, tablet, or computer that does one kind of job.", "steps": ["Find the app on your home screen.", "Tap its picture once to open it."]},
    {"id": "browser", "term": "Browser", "keys": ["browser", "safari", "chrome", "firefox", "edge"], "plain": "A browser is the program you use to read websites. It has a bar at the top for the page address.", "steps": ["Tap the browser picture.", "Type a website address in the top bar and press Go."]},
    {"id": "download", "term": "Download", "keys": ["download", "save file", "install"], "plain": "Download means to copy a file from the internet onto your device so you can use it later.", "steps": ["Tap Download once.", "Open the Files or Downloads folder to find it.", "Only download from a source you trust."]},
    {"id": "offline", "term": "Offline", "keys": ["offline", "no internet", "out of range", "airplane mode"], "plain": "Offline means your device is not using the internet. Some things still work, like saved notes and photos.", "steps": ["If you see Offline, check Wi-Fi or mobile data.", "Saved things can still open without the internet."]},
    {"id": "backup", "term": "Backup", "keys": ["backup", "back up", "copy of my files"], "plain": "A backup is an extra copy of your files. If your device breaks or is lost, the backup can help you get them back.", "steps": ["Keep the backup on a separate drive or a trusted place.", "Test that the backup opens before you need it."]},
    {"id": "battery", "term": "Battery", "keys": ["battery", "charge", "charger", "low power"], "plain": "The battery stores power for your device. A low battery means the device will turn off soon if it is not charged.", "steps": ["Plug in the charger when the battery is low.", "Keep the device cool and out of the sun while it charges."]},
    {"id": "sensor", "term": "Sensor", "keys": ["sensor", "detector", "gauge", "alarm"], "plain": "A sensor is a small device that measures something, like temperature or water level, and sends the reading to your hub.", "steps": ["Check that the sensor is clean and in place.", "Compare the reading with what you see yourself."]},
    {"id": "alert", "term": "Alert", "keys": ["alert", "notification", "warning", "alarm message"], "plain": "An alert is a message that tells you something needs attention. Read it and check the real situation before you act.", "steps": ["Open the alert and read the plain reason.", "Check the real thing, like the door or the water, before you trust it."]},
    {"id": "privacy", "term": "Privacy", "keys": ["privacy", "private", "personal information", "permissions"], "plain": "Privacy means keeping your personal information safe from people you did not choose to share it with.", "steps": ["Do not share your password, bank details, or codes.", "Check app permissions and turn off what the app does not need."]},
    {"id": "scam", "term": "Scam", "keys": ["scam", "fraud", "phishing", "suspicious message", "gift card"], "plain": "A scam is a trick to get your money or personal information. A caller may sound kind, urgent, or official. That does not make it real.", "steps": ["Hang up or close the message.", "Do not send money, gift cards, codes, or passwords.", "Call a person you trust or the company using a number you find yourself."], "safety": True},
    {"id": "two_factor", "term": "Two-step sign-in", "keys": ["two-factor", "2fa", "two step", "verification code", "one-time code"], "plain": "Two-step sign-in asks for your password and a short code sent to your phone. It helps keep others out of your account.", "steps": ["Never give the code to anyone who asks by call or text.", "If you did not try to sign in, change your password and tell a person you trust."], "safety": True},
    {"id": "restart", "term": "Restart", "keys": ["restart", "reboot", "turn it off and on"], "plain": "Restart means to turn the device off and then on again. It can fix a frozen screen or a slow app.", "steps": ["Save what you are doing.", "Turn the device off, wait 10 seconds, and turn it on again."]},
    {"id": "router", "term": "Router", "keys": ["router", "modem", "internet box", "signal"], "plain": "A router is the box that brings the internet to your home. A blinking light may mean it is working or still starting.", "steps": ["Do not unplug it in the middle of an update.", "If the internet is down, check the lights and ask your provider."]},
    {"id": "voice", "term": "Voice control", "keys": ["voice", "speak", "microphone", "mic", "say it"], "plain": "Voice control lets you speak to the device instead of typing. The device may listen only after you tap the microphone button.", "steps": ["Tap the microphone button before you speak.", "Speak slowly and clearly.", "Turn the microphone off when you are done."]},
]


class TranslatorError(common.Round10Error):
    pass


def _card() -> Dict[str, Any]:
    return safety_cards.get_card("elder_tech")


def _matches(text: str, key: str) -> bool:
    pattern = r"(?<![a-z0-9])" + re.escape(key) + r"(?![a-z0-9])"
    return re.search(pattern, text) is not None


def topics() -> List[Dict[str, str]]:
    return [{"id": row["id"], "term": row["term"]} for row in GLOSSARY]


def translate(phrase: str) -> Dict[str, Any]:
    text = common.clean_text(phrase, 300, "phrase", required=True).lower()
    best: Optional[Tuple[int, Dict[str, Any]]] = None
    for row in GLOSSARY:
        for key in row["keys"]:
            if _matches(text, key) and (best is None or len(key) > best[0]):
                best = (len(key), row)
    if best is None:
        return {
            "found": False,
            "phrase": phrase,
            "term": "",
            "plain": "I do not know this term yet. Ask a person you trust. Do not share your password, codes, or bank details with anyone who contacts you first.",
            "steps": ["Write down the word or question.", "Ask a person you trust to show you on your device.", "If someone asks for money or a code, stop and hang up."],
            "say": "I do not know this term yet. Ask a person you trust. Do not share your password, codes, or bank details.",
            "safety": _card(),
            "note": "This tool uses a small fixed list of words. It does not use AI or the internet.",
        }
    row = best[1]
    steps = list(row.get("steps") or [])
    say = " ".join([row["term"] + ".", row["plain"], *steps])
    result: Dict[str, Any] = {
        "found": True,
        "phrase": phrase,
        "term": row["term"],
        "id": row["id"],
        "plain": row["plain"],
        "steps": steps,
        "say": say,
        "safety": _card() if row.get("safety") else None,
        "note": "Plain words from a fixed local list. No AI, account, or internet is used.",
    }
    return result


def speak_translation(phrase: str, *, speaker: Optional[Callable[[str], Any]] = None) -> Dict[str, Any]:
    result = translate(phrase)
    runner = speaker or voice.speak
    try:
        answer = runner(result["say"])
        if isinstance(answer, tuple) and len(answer) == 2:
            spoken, message = bool(answer[0]), str(answer[1] or "")
        else:
            spoken, message = bool(answer), ""
    except Exception as exc:
        spoken, message = False, f"local speech could not run: {exc}"
    result["spoken"] = spoken
    result["speak_message"] = message if spoken else (message or "No local voice engine was found. The words are ready on screen.")
    return result


_PAGE_CSS = """
:root { --ink: #111; --paper: #fff; --line: #111; --focus: #ffbf00; --soft: #f2f2f2; }
* { box-sizing: border-box; }
body { margin: 0; padding: 24px; background: var(--paper); color: var(--ink); font-family: Arial, Helvetica, sans-serif; font-size: 26px; line-height: 1.5; }
main { max-width: 1100px; margin: 0 auto; }
h1 { font-size: 2.2rem; line-height: 1.2; margin: 0 0 12px; }
h2 { font-size: 1.6rem; margin: 28px 0 10px; }
p { max-width: 70ch; }
.big-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 16px; margin: 24px 0; }
button { font: inherit; font-size: 28px; font-weight: 700; min-height: 76px; min-width: 260px; padding: 18px 24px; border: 4px solid var(--line); border-radius: 14px; background: var(--paper); color: var(--ink); cursor: pointer; text-align: left; }
button:hover { background: var(--soft); }
button:focus-visible { outline: 7px solid var(--focus); outline-offset: 4px; }
button.primary { background: #111; color: #fff; }
button.speak { width: 100%; margin-top: 12px; }
#answer { border: 4px solid var(--line); border-radius: 14px; padding: 22px; min-height: 160px; background: #fffef2; font-size: 30px; }
#status { font-size: 24px; margin-top: 10px; }
.warn { border-left: 12px solid #b00020; padding: 14px 18px; background: #fff1f3; }
@media (prefers-reduced-motion: reduce) { * { scroll-behavior: auto !important; } }
"""

_PAGE_JS = """
(function () {
  var answer = document.getElementById('answer');
  var status = document.getElementById('status');
  var last = 'Tap a big button. I will show and say the words.';
  function sayText(text) {
    if ('speechSynthesis' in window && typeof SpeechSynthesisUtterance !== 'undefined') {
      try {
        window.speechSynthesis.cancel();
        var u = new SpeechSynthesisUtterance(text);
        u.lang = 'en-US';
        u.rate = 0.9;
        window.speechSynthesis.speak(u);
        status.textContent = 'Speaking on this device. If you hear nothing, read the words on screen.';
        return;
      } catch (e) {}
    }
    status.textContent = 'No voice is available on this device. Read the words on screen.';
  }
  document.querySelectorAll('button[data-term]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var title = btn.getAttribute('data-title') || '';
      var text = btn.getAttribute('data-say') || '';
      last = title + '\\n\\n' + text;
      answer.textContent = last;
      sayText(title + '. ' + text);
    });
  });
  document.getElementById('speak').addEventListener('click', function () { sayText(last); });
})();
"""


def page_text() -> str:
    buttons = []
    for row in GLOSSARY:
        say = " ".join([row["plain"], *row.get("steps", [])])
        buttons.append(
            f'<button type="button" class="big" data-term="{html.escape(row["id"])}" data-title="{html.escape(row["term"])}" '
            f'data-say="{html.escape(say, quote=True)}">{html.escape(row["term"])}</button>'
        )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>OffGrid Elder Tech Translator</title>
<style>{_PAGE_CSS}</style>
</head>
<body>
<main>
<h1>Elder Tech Translator</h1>
<p>Tap a big word button. The page shows a short answer. If this device has a voice, it reads the answer aloud. It works offline. It does not use the internet, an account, or AI.</p>
<div class="warn"><strong>Never share a password or one-time code.</strong> If someone asks for money, gift cards, or codes, hang up and call a person you trust.</div>
<h2>Choose a word</h2>
<div class="big-grid">
{''.join(buttons)}
</div>
<h2>Answer</h2>
<div id="answer" role="status" aria-live="polite" tabindex="0">Tap a big button. I will show and say the words.</div>
<button type="button" id="speak" class="primary speak">Speak the answer again</button>
<p id="status" role="status" aria-live="polite">Voice is used only when this device has one. Otherwise read the words on screen.</p>
</main>
<script>{_PAGE_JS}</script>
</body>
</html>
"""


def make_page(output: Any) -> Dict[str, Any]:
    path = Path(str(output or "")).expanduser()
    if not str(output or "").strip():
        raise TranslatorError("give a new HTML file path: offgrid elder-translator page --output ~/Desktop/elder-tech.html")
    if path.exists():
        raise TranslatorError(f"refusing to overwrite existing file: {path}")
    html_text = page_text()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(html_text, encoding="utf-8")
    except OSError as exc:
        raise TranslatorError(f"could not write the page: {exc}") from None
    return {
        "message": f"Big-button page saved: {path}. Open it in a browser on this device. It works offline.",
        "page_file": str(path),
        "glossary_count": len(GLOSSARY),
        "big_buttons": True,
        "voice_first": "Uses the device voice when one exists; otherwise shows large text.",
        "offline": True,
        "external_links": 0,
        "note": "No cloud voice, no accounts, no tracking, and no external scripts or styles.",
    }


def format_translation(result: Mapping[str, Any]) -> List[str]:
    lines = [
        "Elder Tech Translator",
        f"Word: {result.get('term') or result.get('phrase')}",
        "Plain answer: " + str(result.get("plain") or ""),
    ]
    for step in result.get("steps") or []:
        lines.append("  - " + step)
    if result.get("spoken") is not None:
        lines.append(("Spoken: yes - " if result.get("spoken") else "Spoken: no - ") + str(result.get("speak_message") or ""))
    if result.get("safety"):
        for line in safety_cards.format_card(result["safety"]):
            lines.append(line)
    lines.append("Note: " + str(result.get("note") or ""))
    return lines


def format_topics(rows: Mapping[str, Any]) -> List[str]:
    return ["Elder Tech Translator words:"] + [f"  {row['id']}: {row['term']}" for row in rows]
