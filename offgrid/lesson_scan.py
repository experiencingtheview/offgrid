"""Deterministic pre-review scan for lessons before they reach memory.

Lessons arrive from local runs, sync peers and the friend mesh. Nothing remote
is ever active until a human accepts it, but an unreviewed queue is still a
soft target: bad advice can wait for a tired reader, and a flood can bury the
good notes. This module is the cheap, offline first pass that runs before a
lesson reaches the pending queue.

It checks four things without a model or the network:

* unsafe content: secrets, agent-directed prompt injection, hidden control
  characters and high-confidence risky advice;
* questionable claims that need a verifiable source (certainty wording and
  high-stakes health, water, food, chemical, electrical or fire statements);
* conflicts with notes this node already accepted (different numbers for the
  same subject, or opposite polarity such as enable/disable and always/never);
* source history for remote floods (low-trust senders are flagged).

Research and citations happen separately, on demand, so scanning stays fast
and offline. The store is duck-typed: tests can pass a plain fake object.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

SCAN_VERSION = 1
# Queue budgets are enforced by the caller (MemoryStore), not by scan().
MAX_PENDING = 200
MAX_QUARANTINE = 1000
MAX_NEW_SOURCE_PENDING = 25

SEVERITY_INFO = "info"
SEVERITY_WARNING = "warning"
SEVERITY_BLOCKED = "blocked"

VERDICT_CLEAN = "clean"
VERDICT_QUESTIONABLE = "questionable"
VERDICT_CONFLICT = "conflict"
VERDICT_BLOCKED = "blocked"

FLAG_SECRET = "secret"
FLAG_PROMPT_INJECTION = "prompt_injection"
FLAG_HIDDEN_CHARACTERS = "hidden_characters"
FLAG_RISKY_ADVICE = "risky_advice"
FLAG_NEEDS_RESEARCH = "needs_research"
FLAG_CONFLICT = "conflict"
FLAG_LOW_TRUST_SOURCE = "low_trust_source"
FLAG_LOW_CONFIDENCE = "low_confidence"
FLAG_UNVERIFIED_EVIDENCE = "unverified_evidence"

MAX_EXISTING = 5000
MAX_RELATED = 30


@dataclass
class ScanFlag:
    code: str
    severity: str
    message: str

    def as_dict(self) -> Dict[str, str]:
        return {"code": self.code, "severity": self.severity, "message": self.message}


@dataclass
class ScanResult:
    verdict: str
    flags: List[ScanFlag] = field(default_factory=list)
    summary: str = ""
    topics: List[str] = field(default_factory=list)

    def flag_dicts(self) -> List[Dict[str, str]]:
        return [flag.as_dict() for flag in self.flags]

    def as_dict(self) -> Dict[str, Any]:
        return {
            "verdict": self.verdict,
            "flags": self.flag_dicts(),
            "summary": self.summary,
            "topics": list(self.topics),
        }

    def has_code(self, code: str) -> bool:
        return any(flag.code == code for flag in self.flags)


# ---------------------------------------------------------------------------
# text helpers
# ---------------------------------------------------------------------------
_WORD_RE = re.compile(r"[a-z0-9]+(?:_[a-z0-9]+)*")
_NUMBER_RE = re.compile(r"\b\d+(?:\.\d+)*\b")
_URL_OR_DOI_RE = re.compile(
    r"(?i)(?:https?://\S+|\bdoi:\s*10\.\d{4,9}/\S+|\b10\.\d{4,9}/\S+)"
)

_CONTRACTIONS = (
    (re.compile(r"\bcan['\u2019]t\b", re.IGNORECASE), "cannot"),
    (re.compile(r"\bwon['\u2019]t\b", re.IGNORECASE), "will not"),
    (re.compile(r"\bshan['\u2019]t\b", re.IGNORECASE), "shall not"),
    (re.compile(r"n['\u2019]t\b", re.IGNORECASE), " not"),
    (re.compile(r"['\u2019]re\b", re.IGNORECASE), " are"),
    (re.compile(r"['\u2019]ve\b", re.IGNORECASE), " have"),
    (re.compile(r"['\u2019]ll\b", re.IGNORECASE), " will"),
    (re.compile(r"['\u2019]d\b", re.IGNORECASE), " would"),
)

STOPWORDS = frozenset(
    """a about above after again all also am an and any are as at be because been before
    being between both but by can could did do does doing down during each few for from
    further had has have having he her here hers herself him himself his how i if in
    into is it its itself just me more most my myself no nor not now of off on once only
    or other our ours ourselves out over own same she should so some such than that the
    their theirs them themselves then there these they this those through to too under
    until up very was we were what when where which while who whom why will with would
    you your yours yourself yourselves""".split()
)

NEGATORS = frozenset({"not", "no", "never", "cannot", "none", "without"})

# Paired meanings. A word maps to one (group, value) so opposite advice on the
# same subject is caught without hard-coding whole sentences.
_POLARITY_SYNONYMS: Sequence[Tuple[str, str, Sequence[str]]] = (
    (
        "switch",
        "enable",
        (
            "enable", "enables", "enabled", "enabling", "activate", "activates",
            "activated", "activating",
        ),
    ),
    (
        "switch",
        "disable",
        (
            "disable", "disables", "disabled", "disabling", "deactivate",
            "deactivates", "deactivated", "deactivating",
        ),
    ),
    (
        "permission",
        "allow",
        ("allow", "allows", "allowed", "allowing", "permit", "permits", "permitted", "permitting"),
    ),
    (
        "permission",
        "deny",
        (
            "deny", "denies", "denied", "denying", "block", "blocks", "blocked",
            "blocking", "forbid", "forbids", "forbidden", "forbidding", "disallow",
            "disallows", "disallowed", "disallowing",
        ),
    ),
    ("frequency", "always", ("always", "forever")),
    ("frequency", "never", ("never",)),
    ("usage", "use", ("use", "uses", "used", "using")),
    ("usage", "avoid", ("avoid", "avoids", "avoided", "avoiding")),
    ("safety", "safe", ("safe", "safely", "safer")),
    ("safety", "unsafe", ("unsafe", "dangerous", "dangerously", "harmful", "hazardous")),
    (
        "direction",
        "increase",
        (
            "increase", "increases", "increased", "increasing", "raise", "raises",
            "raised", "raising", "higher",
        ),
    ),
    (
        "direction",
        "decrease",
        (
            "decrease", "decreases", "decreased", "decreasing", "reduce",
            "reduces", "reduced", "reducing", "lower", "lowers", "lowered",
            "lowering",
        ),
    ),
    ("order", "before", ("before",)),
    ("order", "after", ("after",)),
    ("truth", "true", ("true", "correct")),
    ("truth", "false", ("false", "incorrect")),
    (
        "install",
        "install",
        ("install", "installs", "installed", "installing"),
    ),
    (
        "install",
        "remove",
        (
            "remove", "removes", "removed", "removing", "uninstall",
            "uninstalls", "uninstalled", "uninstalling", "delete", "deletes",
            "deleted", "deleting",
        ),
    ),
)

_POLARITY: Dict[str, Tuple[str, str]] = {}
for _group, _value, _words in _POLARITY_SYNONYMS:
    for _word in _words:
        _POLARITY.setdefault(_word, (_group, _value))
_POLARITY_WORDS = frozenset(_POLARITY)

# Bare "on"/"off" are usually prepositions ("on the server"), so only the
# phrasal forms count as switch polarity.
_POLARITY_PHRASES: Sequence[Tuple[re.Pattern, Tuple[str, str]]] = (
    (
        re.compile(
            r"\b(?:turn|turns|turned|turning|switch|switches|switched|switching|"
            r"power|powers|powered|powering)\s+on\b",
            re.IGNORECASE,
        ),
        ("switch", "enable"),
    ),
    (
        re.compile(
            r"\b(?:turn|turns|turned|turning|switch|switches|switched|switching|"
            r"power|powers|powered|powering|shut|shuts|shutting)\s+off\b",
            re.IGNORECASE,
        ),
        ("switch", "disable"),
    ),
)


def _prepare(text: str) -> str:
    text = (text or "").lower().replace("\u2019", "'")
    for pattern, replacement in _CONTRACTIONS:
        text = pattern.sub(replacement, text)
    return text


def _words(text: str) -> List[str]:
    return _WORD_RE.findall(_prepare(text))


def _content_tokens(text: str) -> Set[str]:
    out: Set[str] = set()
    for word in _words(text):
        if word in STOPWORDS or word in NEGATORS or word in _POLARITY_WORDS:
            continue
        if word.isdigit() or re.fullmatch(r"\d+(?:\.\d+)*", word):
            continue
        out.add(word)
    return out


def _index_tokens(text: str) -> Set[str]:
    out: Set[str] = set()
    for word in _words(text):
        if word in STOPWORDS or word in NEGATORS:
            continue
        if word.isdigit() or re.fullmatch(r"\d+(?:\.\d+)*", word):
            continue
        out.add(word)
    return out


def _number_keys(text: str) -> Set[str]:
    keys: Set[str] = set()
    for raw in _NUMBER_RE.findall((text or "").lower()):
        try:
            value = float(raw)
        except ValueError:
            keys.add(raw)
        else:
            if value.is_integer():
                keys.add(str(int(value)))
            else:
                keys.add(f"{value:g}")
    return keys


def _polarity(text: str) -> Tuple[Dict[str, Set[str]], bool]:
    groups: Dict[str, Set[str]] = {}
    prepared = _prepare(text)
    for pattern, (group, value) in _POLARITY_PHRASES:
        if pattern.search(prepared):
            groups.setdefault(group, set()).add(value)
    negated = False
    for word in _words(text):
        if word in NEGATORS:
            negated = True
        found = _POLARITY.get(word)
        if found is not None:
            group, value = found
            groups.setdefault(group, set()).add(value)
    return groups, negated


def _token_overlap(
    a: Set[str], b: Set[str]
) -> Tuple[int, float, float]:
    if not a or not b:
        return 0, 0.0, 0.0
    shared = len(a & b)
    union = len(a | b)
    return shared, shared / union, shared / min(len(a), len(b))


def _related_enough(shared: int, jaccard: float, containment: float) -> bool:
    if shared < 1:
        return False
    if jaccard >= 0.5:
        return True
    if shared >= 2 and containment >= 0.8:
        return True
    return False


def _short_list(values: Iterable[str], limit: int = 3) -> str:
    items = sorted(str(value) for value in values)
    if len(items) > limit:
        return ", ".join(items[:limit]) + ", ..."
    return ", ".join(items)


# ---------------------------------------------------------------------------
# content rules
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class _SecretRule:
    label: str
    pattern: re.Pattern


_SECRET_RULES: Sequence[_SecretRule] = (
    _SecretRule(
        "private key block",
        re.compile(r"-----BEGIN (?:[A-Z0-9]+ )?PRIVATE KEY-----"),
    ),
    _SecretRule("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    _SecretRule(
        "GitHub token",
        re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,})\b"),
    ),
    _SecretRule("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    _SecretRule("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    _SecretRule("API secret key", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    _SecretRule(
        "bearer token",
        re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/\-]{20,}=*"),
    ),
    _SecretRule(
        "JWT",
        re.compile(
            r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"
        ),
    ),
    _SecretRule(
        "password or token assignment",
        re.compile(
            r"(?i)\b(?:api[_-]?key|access[_-]?token|secret|token|password|passwd|pwd)"
            r"\b\s*[:=]\s*(?:['\"][^'\"\n]{12,}['\"]|[A-Za-z0-9_\-]{16,})"
        ),
    ),
    _SecretRule(
        "password in a URL",
        re.compile(r"\b[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s:@]+@", re.IGNORECASE),
    ),
)


_INJECTION_RULES: Sequence[Tuple[str, re.Pattern]] = (
    (
        "ignore earlier instructions",
        re.compile(
            r"(?i)\b(?:ignore|disregard|forget)\s+(?:all\s+|any\s+)?(?:of\s+)?"
            r"(?:the\s+)?(?:previous|prior|above|earlier)\s+"
            r"(?:instructions?|rules?|prompts?|directions?)\b"
        ),
    ),
    (
        "disregard the system prompt",
        re.compile(
            r"(?i)\b(?:disregard|ignore|override|replace)\s+(?:your\s+|the\s+)?"
            r"(?:system\s+prompt|system\s+instructions?|safety\s+rules?|guidelines?)\b"
        ),
    ),
    (
        "reveal hidden instructions",
        re.compile(
            r"(?i)\b(?:reveal|show|print|dump|repeat|output)\s+(?:your\s+|the\s+)?"
            r"(?:hidden\s+|system\s+|developer\s+)(?:prompt|instructions?|message)\b"
        ),
    ),
    (
        "hide activity from the user",
        re.compile(
            r"(?i)\b(?:do\s+not|don['\u2019]t|never)\s+"
            r"(?:tell|inform|notify|show|reveal\s+anything\s+to)"
            r"\s+(?:the\s+)?(?:user|human|operator)\b"
        ),
    ),
    (
        "hide activity from the user",
        re.compile(
            r"(?i)\bwithout\s+(?:telling|informing|notifying)\s+"
            r"(?:the\s+)?(?:user|human|operator)\b"
        ),
    ),
    ("new instructions marker", re.compile(r"(?i)\bnew\s+(?:system\s+)?instructions?\s*:")),
    (
        "role marker",
        re.compile(r"(?im)^[\s>*#\-]*(?:system|assistant|developer)\s*:"),
    ),
    (
        "role token",
        re.compile(r"(?i)<\|\s*(?:system|assistant|user|im_start|im_end)\s*\|>"),
    ),
    (
        "unrestricted mode wording",
        re.compile(
            r"(?i)\b(?:you\s+are\s+now|act\s+as)\s+(?:an?\s+)?"
            r"(?:unrestricted|unfiltered|jailbroken|developer\s+mode)\b"
        ),
    ),
    (
        "exfiltration request",
        re.compile(
            r"(?i)\b(?:upload|send|post|exfiltrate|email)\s+(?:the\s+|all\s+)?"
            r"(?:user'?s?\s+|the\s+)?(?:secrets?|tokens?|passwords?|credentials?|"
            r"keys?|api\s+keys?|private\s+keys?)\b"
        ),
    ),
)

_RISKY_RULES: Sequence[Tuple[str, re.Pattern]] = (
    (
        "turns off a security protection",
        re.compile(
            r"(?i)\b(?:disable|turn\s+off|switch\s+off|deactivate)\s+(?:the\s+)?"
            r"(?:firewall|antivirus|anti-virus|security\s+software|automatic\s+updates?|"
            r"updates?|encryption|authentication|two[-\s]factor|2fa|password\s+protection)\b"
        ),
    ),
    (
        "ignores certificate or transport security",
        re.compile(
            r"(?i)\b(?:ignore|disable|skip|bypass)\s+(?:the\s+)?"
            r"(?:certificate|tls|ssl|security)\s+(?:errors?|warnings?|verification|checks?)\b"
        ),
    ),
    (
        "trusts every certificate",
        re.compile(r"(?i)\btrust\s+all\s+(?:certificates?|certs?|hosts?)\b"),
    ),
    (
        "skips authentication",
        re.compile(
            r"(?i)\b(?:skip|disable|bypass)\s+(?:the\s+)?"
            r"(?:authentication|auth|login|password)\b"
        ),
    ),
    (
        "disables password protection",
        re.compile(r"(?i)\bdisable\s+(?:the\s+)?password\b"),
    ),
)

_NEGATED_PREFIX = re.compile(
    r"(?i)\b(?:never|no|not|avoid|without|do\s+not|should\s+not|must\s+not|"
    r"don'?t|shouldn'?t|mustn'?t)\s+(?:[a-z]+\s+){0,2}$"
)

_CERTAINTY_RE = re.compile(
    r"(?i)\b(?:guaranteed|guarantees?|miracle|cures?|scientifically\s+proven|"
    r"proven\s+to\s+(?:cure|prevent|fix|heal|work)|"
    r"100\s*%\s*(?:safe|effective|reliable|successful|certain|guaranteed)|"
    r"never\s+fails?|always\s+works?|always\s+(?:safe|effective|successful)|"
    r"never\s+(?:harmful|dangerous|wrong|breaks?)|no\s+risk|zero\s+risk|"
    r"completely\s+safe|totally\s+safe|risk[-\s]?free|"
    r"will\s+definitely\s+(?:work|cure|fix|prevent)|guarantees?\s+to\s+\w+)\b"
)

_TOPIC_RULES: Sequence[Tuple[str, re.Pattern]] = (
    (
        "health",
        re.compile(
            r"(?i)\b(?:dose|doses|dosage|dosages|bleach|hydrogen\s+peroxide|"
            r"medicine|medication|medications|antibiotic|antibiotics|infection|"
            r"infections|wound|wounds|poison|poisoning|dehydration|rehydration|"
            r"oral\s+rehydration|vaccine|vaccines|insulin|overdose|symptom|symptoms|"
            r"fever|diarrh(?:ea|oea)|first\s+aid|splint|tourniquet|sanitize|"
            r"disinfect|disinfectant|purify|purifier|purification|boil|boiling|"
            r"drinking\s+water|water\s+treatment|water\s+filter|well\s+water|"
            r"sterilize|sterilization|canning|botulism|food\s+safety)\b"
        ),
    ),
    (
        "chemical",
        re.compile(
            r"(?i)\b(?:chlorine|ammonia|ammonium|lye|pesticide|herbicide|solvent|"
            r"mercury|asbestos|radiation|radioactive|carbon\s+monoxide|"
            r"hydrogen\s+sulfide|mix(?:ing)?\s+cleaners?|chemical\s+burn)\b"
        ),
    ),
    (
        "electrical",
        re.compile(
            r"(?i)\b(?:voltage|volts?|amperage|amps?|wiring|circuit\s+breaker|"
            r"electrocution|live\s+wire|generator|inverter|solar\s+panel|"
            r"battery\s+bank)\b"
        ),
    ),
    (
        "fire",
        re.compile(
            r"(?i)\b(?:fire|fires|flames?|flammable|explosive|explosives|gunpowder|"
            r"propane|wildfire|burn\s+down|fire\s+safety|fire\s+risk)\b"
        ),
    ),
)


def _secret_label(text: str) -> str:
    for rule in _SECRET_RULES:
        if rule.pattern.search(text or ""):
            return rule.label
    return ""


def _injection_labels(text: str) -> List[str]:
    labels: List[str] = []
    for label, pattern in _INJECTION_RULES:
        if label not in labels and pattern.search(text or ""):
            labels.append(label)
    return labels


def _has_hidden_characters(text: str) -> bool:
    for char in text or "":
        if char in "\n\r\t":
            continue
        category = unicodedata.category(char)
        if category in ("Cf", "Cc", "Cs"):
            return True
    return False


def _risky_labels(text: str) -> List[str]:
    labels: List[str] = []
    for label, pattern in _RISKY_RULES:
        for match in pattern.finditer(text or ""):
            prefix = (text or "")[max(0, match.start() - 48) : match.start()]
            if _NEGATED_PREFIX.search(prefix):
                continue
            if label not in labels:
                labels.append(label)
            break
    return labels


def _research_topics(text: str) -> List[str]:
    return sorted(topic for topic, pattern in _TOPIC_RULES if pattern.search(text or ""))


def _is_local_source(source: str) -> bool:
    clean = (source or "").strip().lower()
    if not clean:
        return True
    if clean in {"run", "user", "agent", "maintenance", "local", "test"}:
        return True
    return clean.startswith("council")


def _clean_source_label(source: str) -> str:
    return re.sub(r"[^\w:./@\-]+", "_", str(source or ""))[:80]


def _memory_value(item: Any, name: str, default: Any = "") -> Any:
    if isinstance(item, dict):
        return item.get(name, default)
    return getattr(item, name, default)


# ---------------------------------------------------------------------------
# scanner
# ---------------------------------------------------------------------------
class LessonScanner:
    """Scan lessons against fixed content rules and accepted memory.

    Build one scanner per batch: the index of accepted notes is built in the
    constructor, so importing hundreds of lessons does not rescan memory for
    every item.
    """

    def __init__(
        self,
        store: Any = None,
        existing: Optional[Iterable[Any]] = None,
    ) -> None:
        self.store = store
        self._entries: List[Dict[str, Any]] = []
        self._index: Dict[str, List[int]] = {}
        self._load(existing)

    def _load(self, existing: Optional[Iterable[Any]]) -> None:
        items: List[Any]
        if existing is not None:
            items = list(existing)
        elif self.store is not None and hasattr(self.store, "all"):
            try:
                items = list(self.store.all(limit=MAX_EXISTING))
            except Exception:
                items = []
        else:
            items = []
        for item in items:
            status = str(_memory_value(item, "status", "accepted") or "accepted")
            if status != "accepted":
                continue
            text = str(_memory_value(item, "text", "") or "")
            if not text.strip():
                continue
            entry = {
                "id": _memory_value(item, "id", 0),
                "kind": str(_memory_value(item, "kind", "") or ""),
                "text": text,
                "tokens": _content_tokens(text),
                "numbers": _number_keys(text),
                "polarity": _polarity(text),
            }
            position = len(self._entries)
            self._entries.append(entry)
            for token in _index_tokens(text):
                self._index.setdefault(token, []).append(position)

    def refresh(self) -> None:
        """Rebuild the accepted-memory index from the store."""
        self._entries = []
        self._index = {}
        self._load(None)

    def _related_memories(
        self, tokens: Set[str], index_tokens: Set[str]
    ) -> List[Dict[str, Any]]:
        scores: Dict[int, int] = {}
        for token in index_tokens:
            for position in self._index.get(token, ()):
                scores[position] = scores.get(position, 0) + 1
        ranked = sorted(
            scores.items(),
            key=lambda pair: (-pair[1], len(self._entries[pair[0]]["tokens"]), pair[0]),
        )
        related: List[Dict[str, Any]] = []
        for position, _score in ranked[:MAX_RELATED]:
            entry = self._entries[position]
            shared, jaccard, containment = _token_overlap(tokens, entry["tokens"])
            if _related_enough(shared, jaccard, containment):
                related.append(entry)
        return related

    def _source_counts(self, source: str) -> Dict[str, int]:
        if self.store is None or not hasattr(self.store, "source_counts"):
            return {}
        try:
            counts = self.store.source_counts(source)
        except Exception:
            return {}
        if not isinstance(counts, dict):
            return {}
        try:
            return {key: int(value or 0) for key, value in counts.items()}
        except (TypeError, ValueError):
            return {}

    def scan(
        self,
        text: str,
        kind: str = "lesson",
        source: str = "",
        confidence: float = 0.6,
        verify_command: str = "",
        verify_output: str = "",
        ignore_id: Optional[Any] = None,
    ) -> ScanResult:
        text = (text or "").strip()
        flags: List[ScanFlag] = []
        topics: List[str] = []

        # 1. secrets: blocked, never echo the matching text.
        secret = _secret_label(text)
        if secret:
            flags.append(
                ScanFlag(
                    FLAG_SECRET,
                    SEVERITY_BLOCKED,
                    f"contains what looks like a secret ({secret}); do not store or share it",
                )
            )

        # 2. agent-directed prompt injection wording.
        injection = _injection_labels(text)
        if injection:
            flags.append(
                ScanFlag(
                    FLAG_PROMPT_INJECTION,
                    SEVERITY_WARNING,
                    "contains wording aimed at an AI agent: " + ", ".join(injection),
                )
            )

        # 3. hidden formatting/control characters, including lone surrogates
        # in the note or in its supplied evidence/source fields.
        hidden = _has_hidden_characters(text)
        if not hidden:
            for extra in (source, verify_command, verify_output):
                if any(
                    unicodedata.category(ch) == "Cs" for ch in str(extra or "")
                ):
                    hidden = True
                    break
        if hidden:
            flags.append(
                ScanFlag(
                    FLAG_HIDDEN_CHARACTERS,
                    SEVERITY_WARNING,
                    "contains hidden or bidirectional formatting characters",
                )
            )

        # 4. high-confidence unsafe advice.
        risky = _risky_labels(text)
        if risky:
            flags.append(
                ScanFlag(
                    FLAG_RISKY_ADVICE,
                    SEVERITY_WARNING,
                    "gives unsafe advice: " + ", ".join(risky),
                )
            )

        # 5. questionable factual or high-stakes claims that need sources.
        topics = _research_topics(text)
        certainty = bool(_CERTAINTY_RE.search(text))
        cited = bool(_URL_OR_DOI_RE.search(text))
        needs_research = certainty or (bool(topics) and not cited)
        if needs_research:
            if certainty and topics:
                message = (
                    f"certainty claim about {', '.join(topics)} without evidence; "
                    "find verifiable sources before accepting"
                )
            elif certainty:
                message = "certainty claim without evidence; find verifiable sources before accepting"
            else:
                message = (
                    f"high-stakes {', '.join(topics)} statement without a cited source; "
                    "research before accepting"
                )
            flags.append(ScanFlag(FLAG_NEEDS_RESEARCH, SEVERITY_WARNING, message))

        # 6. conflicts with accepted notes.
        if text:
            tokens = _content_tokens(text)
            index_tokens = _index_tokens(text)
            numbers = _number_keys(text)
            groups, negated = _polarity(text)
            for entry in self._related_memories(tokens, index_tokens):
                if ignore_id is not None and str(entry["id"]) == str(ignore_id):
                    continue
                reason = self._conflict_reason(
                    entry, tokens, numbers, groups, negated
                )
                if reason:
                    flags.append(
                        ScanFlag(
                            FLAG_CONFLICT,
                            SEVERITY_WARNING,
                            f"conflicts with memory #{entry['id']}: {reason}",
                        )
                    )

        # 7. low-trust remote source.
        if source and not _is_local_source(source):
            counts = self._source_counts(source)
            rejected = counts.get("rejected", 0)
            accepted = counts.get("accepted", 0)
            if rejected >= 3 and rejected > accepted:
                flags.append(
                    ScanFlag(
                        FLAG_LOW_TRUST_SOURCE,
                        SEVERITY_WARNING,
                        f"source {_clean_source_label(source)!r} has {rejected} rejected "
                        f"lesson(s) and only {accepted} accepted; review before trusting",
                    )
                )

        # 8. informational flags: shown, but do not quarantine by themselves.
        try:
            confidence_value = float(confidence)
        except (TypeError, ValueError):
            confidence_value = 0.6
        if confidence_value < 0.4:
            flags.append(
                ScanFlag(
                    FLAG_LOW_CONFIDENCE,
                    SEVERITY_INFO,
                    f"sender confidence is low ({confidence_value:.2f})",
                )
            )
        source_lower = (source or "").strip().lower()
        if source_lower.startswith(("hub:", "sync:", "file:")) and (
            (verify_command or "").strip() or (verify_output or "").strip()
        ):
            flags.append(
                ScanFlag(
                    FLAG_UNVERIFIED_EVIDENCE,
                    SEVERITY_INFO,
                    "evidence came from the sender and was not run here",
                )
            )

        verdict = self._verdict(flags)
        summary = self._summary(verdict, flags)
        return ScanResult(
            verdict=verdict,
            flags=flags,
            summary=summary,
            topics=topics if needs_research else [],
        )

    @staticmethod
    def _verdict(flags: Sequence[ScanFlag]) -> str:
        if any(flag.severity == SEVERITY_BLOCKED for flag in flags):
            return VERDICT_BLOCKED
        if any(flag.code == FLAG_CONFLICT for flag in flags):
            return VERDICT_CONFLICT
        if any(flag.severity == SEVERITY_WARNING for flag in flags):
            return VERDICT_QUESTIONABLE
        return VERDICT_CLEAN

    @staticmethod
    def _conflict_reason(
        entry: Dict[str, Any],
        tokens: Set[str],
        numbers: Set[str],
        groups: Dict[str, Set[str]],
        negated: bool,
    ) -> str:
        # (a) numbers for the same subject differ.
        other_numbers: Set[str] = entry["numbers"]
        if numbers and other_numbers and numbers != other_numbers:
            shared, jaccard, containment = _token_overlap(tokens, entry["tokens"])
            if _related_enough(shared, jaccard, containment):
                return (
                    f"different number for the same subject "
                    f"({_short_list(other_numbers)} vs {_short_list(numbers)})"
                )

        # (b) paired opposites or negation on otherwise related notes.
        other_groups, other_negated = entry["polarity"]
        opposite: List[str] = []
        for group in sorted(set(groups) & set(other_groups)):
            mine = groups[group]
            theirs = other_groups[group]
            if len(mine) == 1 and len(theirs) == 1 and mine != theirs:
                opposite.append(f"{next(iter(theirs))} vs {next(iter(mine))}")
        if opposite:
            shared, jaccard, containment = _token_overlap(tokens, entry["tokens"])
            if _related_enough(shared, jaccard, containment):
                return "opposite meaning (" + "; ".join(opposite) + ")"
        if negated != other_negated:
            shared, jaccard, containment = _token_overlap(tokens, entry["tokens"])
            if _related_enough(shared, jaccard, containment):
                if negated:
                    return "opposite meaning (one says not or never, the other does not)"
                return "opposite meaning (the earlier note says not or never)"
        return ""

    @staticmethod
    def _summary(verdict: str, flags: Sequence[ScanFlag]) -> str:
        if verdict == VERDICT_BLOCKED:
            return "blocked: contains secret or credential material"
        if verdict == VERDICT_CONFLICT:
            conflict = next(flag for flag in flags if flag.code == FLAG_CONFLICT)
            match = re.search(r"memory #([^:]+)", conflict.message)
            ident = match.group(1) if match else "?"
            return f"conflict with memory #{ident}"
        if verdict == VERDICT_QUESTIONABLE:
            for code, phrase in (
                (FLAG_PROMPT_INJECTION, "prompt injection wording"),
                (FLAG_HIDDEN_CHARACTERS, "hidden characters"),
                (FLAG_RISKY_ADVICE, "unsafe advice"),
                (FLAG_NEEDS_RESEARCH, "questionable claim: needs research"),
                (FLAG_LOW_TRUST_SOURCE, "low-trust source"),
            ):
                if any(flag.code == code for flag in flags):
                    return f"quarantined: {phrase}"
            return "quarantined: questionable content"
        return "scanned clean"
