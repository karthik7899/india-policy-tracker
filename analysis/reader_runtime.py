"""One runtime under every AI reader: the models, what they did this run, and
the report of it.

WHY. The event reader, the thesis check, its second reading and Ask each built
their own chain of models, and nothing joined them. On 24 Oct a recording of
the readers took twelve minutes, most of it three chains each waiting out the
same busy gemini-3.8-flash and the two models after it. The second reading,
which leaves out the lite model that was answering, started again at the
busy one in every daily run. The event and thesis chains also held
text-to-speech and image models, and which models failed, and why, was
written nowhere. One record per run now answers all of it:

  * Every chain is ordered by what this run has seen: the model that last
    answered first, then the rest as configured, then any that failed this
    run. A later reader starts where an earlier one succeeded. A model that
    failed is still tried when everything else has failed too, so a
    passing fault cannot shut out the rest of the run.
  * Models built for other media never enter a chain.
  * The key's model list is asked for once a run, not once per reader.
  * Each reader's calls, the models that answered it and the ones that
    failed, with the reason, make the run's report: the log line, and the
    System view's AI readers panel.

A run is a process: the daily briefing, a reader-eval recording, an answer to
a question. reset_run() starts a new one (tests).
"""

import os
import re
import threading
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from typing import (
    Any,
    Callable,
    Dict,
    Iterable,
    Iterator,
    List,
    Optional,
    Tuple,
    TypeVar,
)

from logger import log

T = TypeVar("T")
R = TypeVar("R")

# The model is configuration, not code: GEMINI_MODEL (a repository variable in
# the workflow) overrides the balanced default, and GEMINI_FAST_MODEL overrides
# the high-throughput Lite default.
DEFAULT_MODEL = "gemini-4-hydrogen"
FAST_MODEL = "gemini-3.5-flash-lite"

# Tried in order when the primary model is busy, retired or out of quota;
# override with GEMINI_FALLBACK_MODELS (comma-separated).
FALLBACK_MODELS = (
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash-lite",
    "gemini-2.5-flash-lite",
)
FAST_FALLBACKS = (
    "gemini-3.6-flash",
    "gemini-3.1-flash-lite",
    "gemini-4-hydrogen",
    "gemini-3.8-flash",
    "gemini-2.5-flash-lite",
)
API_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
)
MODELS_URL = "https://generativelanguage.googleapis.com/v1beta/models"

# Models for other media or real-time voice, never asked for static text/JSON.
NOT_FOR_TEXT = ("tts", "image", "audio", "embedding", "live", "transcribe")

TIMEOUT_S = 45
# Server-side failures worth retrying, and how. Short backoff keeps failover
# fast across healthy fallback models instead of stalling on a loaded model.
_TRANSIENT = {500, 502, 503, 504}
RETRY_ATTEMPTS = 3
RETRY_BASE_S = 3
RETRY_CAP_S = 15
# Brief retry on a burst 429 before failing over to another model's quota.
RATE_LIMIT_WAIT_S = 2.0
RATE_LIMIT_MAX_WAIT_S = 8.0


class ReaderUnavailable(Exception):
    """The API cannot be used this run. The message says why, for the log.

    ``model_specific`` marks failures another model might not share — this
    one busy, retired, or out of its own quota — so the fallback chain moves
    on. A refused key or a dead network would fail every model the same way,
    and trying the rest would only spend the run's time.
    """

    def __init__(self, message: str, model_specific: bool = False):
        super().__init__(message)
        self.model_specific = model_specific


# A transport takes the prompt text and returns the model's JSON text. Tests
# pass a fake; production uses gemini_transport().
Transport = Callable[[str], str]


def _backoff(resp, attempt: int) -> float:
    """Seconds before the next attempt: Retry-After if given, else doubling."""
    try:
        after = float((resp.headers or {}).get("Retry-After", ""))
    except (AttributeError, TypeError, ValueError):
        after = None
    wait = after if after is not None else RETRY_BASE_S * 2 ** (attempt - 1)
    return max(0.0, min(wait, RETRY_CAP_S))


def _version_tuple(name: str) -> Tuple[int, ...]:
    if not name.startswith("gemini-"):
        return ()
    return tuple(
        int(n) for n in re.findall(r"\d+", name.split("-", 2)[1] if "-" in name else "")
    )


def _supports_sampling_temperature(model: str) -> bool:
    """Gemini 3.6+, 3.5 Flash-Lite, and Gemini 4 deprecate temperature."""
    low = (model or "").lower()
    if "gemini-3.5-flash-lite" in low:
        return False
    nums = _version_tuple(low)
    if nums and (nums[0] >= 4 or (nums[0] == 3 and len(nums) > 1 and nums[1] >= 6)):
        return False
    return True


def _thinking_config(model: str, thinking: Optional[str]) -> Optional[Dict[str, Any]]:
    """Map requested thinking effort ('minimal'|'low'|'medium'|'high') onto
    the model's supported GenerateContent thinkingConfig field."""
    if not thinking:
        return None
    level = str(thinking).strip().lower()
    if level not in ("minimal", "low", "medium", "high"):
        return None
    low = (model or "").lower()
    nums = _version_tuple(low)
    if not nums:
        return None
    if nums[0] == 2:
        if "flash" not in low:
            return None
        budgets = {"minimal": 0, "low": 0, "medium": 2048, "high": 8192}
        return {"thinkingBudget": budgets[level]}
    if nums[0] >= 4 or "3.8" in low or "3.7" in low or "pro" in low:
        # Gemini 4 and Gemini 3.8 Flash reject MINIMAL; clamp to LOW cleanly.
        if level == "minimal":
            level = "low"
        return {"thinkingLevel": level.upper()}
    if nums[0] >= 3:
        return {"thinkingLevel": level.upper()}
    return None


def _retry_after_seconds(resp, default: float, cap: float) -> float:
    try:
        after = float((resp.headers or {}).get("Retry-After", ""))
    except (AttributeError, TypeError, ValueError):
        after = None
    wait_s = after if after is not None else default
    return max(0.0, min(wait_s, cap))


def gemini_transport(
    api_key: str,
    model: str,
    schema: Optional[Dict[str, Any]] = None,
    text: bool = False,
    thinking: Optional[str] = None,
) -> Transport:
    """One model's transport. ``schema`` is the reader's response schema;
    ``text`` asks for prose instead of JSON, for answering a question
    (scripts/dashboard_actions.py). ``thinking`` optionally caps reasoning
    effort ('minimal'|'low'|'medium'|'high') for low latency."""
    import requests

    url = API_URL.format(model=model)
    thinking_cfg = _thinking_config(model, thinking)

    def call(prompt: str) -> str:
        config: Dict[str, Any] = {}
        if _supports_sampling_temperature(model):
            config["temperature"] = 0
        if thinking_cfg:
            config["thinkingConfig"] = dict(thinking_cfg)
        if not text:
            config["responseMimeType"] = "application/json"
            if schema:
                config["responseSchema"] = schema
        body = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": config,
        }
        headers = {
            "x-goog-api-key": api_key,
            "Content-Type": "application/json",
        }
        # 5xx is Google's side and usually brief: retry with short backoff
        # before failing over. Give a burst 429 one short chance if Retry-After
        # is small, otherwise hand off to another model's separate quota.
        rate_retried = False
        slow = False
        resp = None
        error = ""
        attempt = 1
        while attempt <= RETRY_ATTEMPTS:
            try:
                resp = requests.post(
                    url,
                    headers=headers,
                    json=body,
                    timeout=TIMEOUT_S,
                )
            except requests.RequestException as e:
                resp, error = None, f"request failed: {e!r}"
                # A read timeout means the connection was made and this model
                # did not answer in time: busy, like a 503, so another may
                # answer.
                slow = isinstance(e, requests.exceptions.ReadTimeout)
            else:
                if resp.status_code == 429 and not rate_retried:
                    rate_wait = _retry_after_seconds(
                        resp, RATE_LIMIT_WAIT_S, RATE_LIMIT_MAX_WAIT_S
                    )
                    if rate_wait <= RATE_LIMIT_MAX_WAIT_S:
                        rate_retried = True
                        time.sleep(rate_wait)
                        continue
                if resp.status_code not in _TRANSIENT:
                    break
                error = f"Gemini unavailable ({resp.status_code})"
            if attempt < RETRY_ATTEMPTS:
                time.sleep(_backoff(resp, attempt))
            attempt += 1
        else:
            raise ReaderUnavailable(
                f"{error} after {RETRY_ATTEMPTS} attempts; resuming next run",
                model_specific=resp is not None or slow,
            )
        if resp.status_code == 404:
            raise ReaderUnavailable(
                f"model {model!r} not found (404) — set GEMINI_MODEL to a current model",
                model_specific=True,
            )
        if resp.status_code in (401, 403):
            raise ReaderUnavailable(f"key refused ({resp.status_code})")
        if resp.status_code == 429:
            # Gemini quotas are per model, so another may still have room.
            raise ReaderUnavailable(
                "quota or rate limit reached (429); resuming next run",
                model_specific=True,
            )
        if resp.status_code != 200:
            raise ReaderUnavailable(
                f"HTTP {resp.status_code}: {resp.text[:200]}", model_specific=True
            )
        try:
            return resp.json()["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError, ValueError) as e:
            # A blocked or empty candidate. Not worth failing the batch over.
            raise ReaderUnavailable(
                f"unexpected response shape: {e!r}", model_specific=True
            )

    return call


def model_chain(tier: Optional[str] = None) -> List[str]:
    """Models to try, in order: configured primary, then fallbacks.

    ``tier="fast"`` leads with ``GEMINI_FAST_MODEL`` or ``FAST_MODEL`` (for
    high-volume structured JSON extraction). ``GEMINI_MODEL`` replaces the
    primary for balanced/default tasks; ``GEMINI_FALLBACK_MODELS`` overrides
    the fallback list. Duplicates are dropped so no model is tried twice.
    """
    env_model = os.environ.get("GEMINI_MODEL", "").strip()
    env_fast = os.environ.get("GEMINI_FAST_MODEL", "").strip()
    raw = os.environ.get("GEMINI_FALLBACK_MODELS", "").strip()
    if tier == "fast":
        first = env_fast or FAST_MODEL
        rest = (
            [m.strip() for m in raw.split(",")]
            if raw
            else [*([] if not env_model else [env_model]), *FAST_FALLBACKS]
        )
    else:
        first = env_model or DEFAULT_MODEL
        rest = [m.strip() for m in raw.split(",")] if raw else list(FALLBACK_MODELS)
    return list(dict.fromkeys(m for m in [first, *rest] if m))


def _version_key(name: str):
    """Sort key putting the newest model first: gemini-3.8 before gemini-2.5.

    Numbers are compared as numbers, so 3.10 sorts after 3.8. Stable ("-001")
    and unsuffixed names come before previews and experiments of the same
    version, which change without notice.
    """
    nums = [
        int(n) for n in re.findall(r"\d+", name.split("-", 2)[1] if "-" in name else "")
    ]
    unstable = any(t in name for t in ("preview", "exp", "latest"))
    return (not nums, [-n for n in nums], unstable, name)


def _is_fast_or_flash_model(name: str) -> bool:
    if any(x in name for x in NOT_FOR_TEXT):
        return False
    return (
        "flash" in name
        or name == "gemini-4-hydrogen"
        or name.startswith("gemini-4-hydrogen-")
    )


def discover_models(api_key: str) -> List[str]:
    """Fast/flash models this key can call, newest first; [] if unavailable.

    Asks the API which models the key can use rather than guessing static IDs.
    Includes flash models and Gemini 4 Hydrogen, excluding pro/heavy models and
    non-text media variants that support generateContent.
    """
    import requests

    try:
        resp = requests.get(
            MODELS_URL,
            headers={"x-goog-api-key": api_key},
            params={"pageSize": 200},
            timeout=TIMEOUT_S,
        )
        if resp.status_code != 200:
            log.info(f"LLM reader: model list unavailable ({resp.status_code}).")
            return []
        found = []
        for m in resp.json().get("models") or []:
            name = str(m.get("name") or "").removeprefix("models/")
            methods = m.get("supportedGenerationMethods") or []
            if _is_fast_or_flash_model(name) and "generateContent" in methods:
                found.append(name)
        found.sort(key=_version_key)
        log.info(
            "LLM reader: key can use "
            + (", ".join(found) if found else "no flash models")
            + "."
        )
        return found
    except Exception as e:  # noqa: BLE001 - discovery is a convenience
        log.info(f"LLM reader: model list unavailable ({e!r}).")
        return []


# ---------------------------------------------------------------------------
# the run
# ---------------------------------------------------------------------------


class Run:
    """What this run's readers have learned about the models, and spent."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.listed: Optional[List[str]] = None
        self.last: Optional[str] = None
        self.last_by_tier: Dict[str, str] = {}
        self.failed: Dict[str, str] = {}
        self.readers: Dict[str, Dict[str, Any]] = {}

    def models(self, api_key: str) -> List[str]:
        """The key's flash models, asked for once a run."""
        with self._lock:
            if self.listed is not None:
                return self.listed
        discovered = discover_models(api_key)
        with self._lock:
            if self.listed is None:
                self.listed = discovered
            return self.listed

    def order(self, names: List[str], tier: Optional[str] = None) -> List[str]:
        """``names`` as this run has found them: the model that last answered
        (for ``tier`` when specified) first, then the rest in order, then any
        that failed."""
        with self._lock:
            fresh = [n for n in names if n not in self.failed]
            preferred = self.last if tier is None else self.last_by_tier.get(tier)
            if preferred in fresh:
                fresh = [preferred] + [n for n in fresh if n != preferred]
            return fresh + [n for n in names if n in self.failed]

    def record(self, reader: str) -> Dict[str, Any]:
        with self._lock:
            return self.readers.setdefault(
                reader, {"calls": 0, "seconds": 0.0, "answered": {}, "failed": {}}
            )

    def add_call(self, reader: str) -> None:
        with self._lock:
            self.record(reader)["calls"] += 1

    def add_seconds(self, reader: str, elapsed: float) -> None:
        with self._lock:
            self.record(reader)["seconds"] += elapsed

    def answered(self, reader: str, model: str, tier: Optional[str] = None) -> None:
        with self._lock:
            self.last = model
            if tier is not None:
                self.last_by_tier[tier] = model
            self.failed.pop(model, None)
            counts = self.record(reader)["answered"]
            counts[model] = counts.get(model, 0) + 1

    def refused(self, reader: str, model: str, error: ReaderUnavailable) -> None:
        """A model's failure. Only one of its own sets it aside for the run;
        a refused key or a dead network says nothing about the model."""
        with self._lock:
            if error.model_specific:
                self.failed[model] = str(error)
            failed = self.record(reader)["failed"]
            entry = failed.setdefault(model, {"count": 0, "reason": ""})
            entry["count"] += 1
            entry["reason"] = str(error)


RUN = Run()


def reset_run() -> Run:
    """Start a new run: nothing known about any model, nothing spent."""
    global RUN
    RUN = Run()
    return RUN


def chained_transport(
    transports: List[Tuple[str, Transport]],
    reader: str = "reader",
    tier: Optional[str] = None,
) -> Transport:
    """Try each model in turn, in the order this run has found them."""
    by_name = dict(transports)
    names = list(by_name)
    state_lock = threading.Lock()

    def call(prompt: str) -> str:
        run = RUN
        run.add_call(reader)
        failures = []
        started = time.monotonic()
        try:
            for name in run.order(names, tier=tier):
                try:
                    text = by_name[name](prompt)
                except ReaderUnavailable as e:
                    failures.append(f"{name}: {e}")
                    run.refused(reader, name, e)
                    if not e.model_specific:
                        raise ReaderUnavailable("; ".join(failures))
                    continue
                run.answered(reader, name, tier=tier)
                with state_lock:
                    call.model = name
                return text
            raise ReaderUnavailable("every model failed — " + "; ".join(failures))
        finally:
            run.add_seconds(reader, time.monotonic() - started)

    call.model = None
    return call


def default_transport(
    schema: Optional[Dict[str, Any]] = None,
    text: bool = False,
    exclude: Tuple[str, ...] = (),
    reader: str = "reader",
    tier: Optional[str] = None,
    thinking: Optional[str] = None,
) -> Tuple[Optional[Transport], str]:
    """The model chain for one reader. ``exclude`` drops any model whose name
    contains one of the strings. ``tier`` ('fast'|'balanced') picks between
    Lite throughput and Hydrogen/Flash synthesis, and ``thinking`` caps
    reasoning effort for lower latency."""
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        return None, "GEMINI_API_KEY not set"
    if thinking is None:
        if tier == "fast":
            thinking = "minimal"
        elif tier == "balanced":
            thinking = "low"
    configured = model_chain(tier=tier)
    discovered = (
        [] if os.environ.get("GEMINI_FALLBACK_MODELS", "").strip() else RUN.models(key)
    )
    if tier == "fast":
        lite_first = [m for m in discovered if "lite" in m]
        others = [m for m in discovered if "lite" not in m]
        discovered = lite_first + others
    chain = list(dict.fromkeys(configured[:1] + discovered + configured[1:]))
    chain = [m for m in chain if not any(x in m for x in NOT_FOR_TEXT + exclude)]
    if not chain:
        return None, "no model left after excluding " + ", ".join(
            exclude + NOT_FOR_TEXT
        )
    transport = chained_transport(
        [(m, gemini_transport(key, m, schema, text, thinking=thinking)) for m in chain],
        reader,
        tier=tier,
    )
    # Mark live runtime transports safe for bounded batch concurrency.
    transport.concurrent = True
    return transport, " → ".join(RUN.order(chain, tier=tier))


def run_batches(
    chunks: Iterable[T],
    worker: Callable[[T], R],
    max_workers: int = 3,
    pause_s: float = 0.25,
    concurrent: bool = False,
    sleep: Optional[Callable[[float], None]] = None,
) -> Iterator[Tuple[T, R]]:
    """Yield ``(chunk, worker(chunk))`` across ``chunks`` incrementally.

    When ``concurrent`` is True and more than one chunk is queued, executes
    up to ``max_workers`` batches in parallel using a bounded sliding window.
    If ``ReaderUnavailable`` fires on any batch, stops queuing further batches,
    drains already-started work so earlier completions are still yielded and
    cached, then re-raises the error.
    """
    chunk_list = list(chunks)
    if not chunk_list:
        return
    pause_fn = sleep or time.sleep
    if not concurrent or max_workers <= 1 or len(chunk_list) == 1:
        for idx, chunk in enumerate(chunk_list):
            if idx > 0 and pause_s > 0:
                pause_fn(pause_s)
            yield chunk, worker(chunk)
        return

    workers = min(max_workers, len(chunk_list))
    stagger_s = min(pause_s, 0.15) if pause_s > 0 else 0.0
    fatal: Optional[ReaderUnavailable] = None
    next_idx = 0
    pending: Dict[Future, T] = {}

    with ThreadPoolExecutor(max_workers=workers) as pool:
        while next_idx < workers and next_idx < len(chunk_list):
            if next_idx > 0 and stagger_s > 0:
                pause_fn(stagger_s)
            chunk = chunk_list[next_idx]
            pending[pool.submit(worker, chunk)] = chunk
            next_idx += 1

        while pending:
            done, _ = wait(pending.keys(), return_when=FIRST_COMPLETED)
            for fut in done:
                chunk = pending.pop(fut)
                try:
                    result = fut.result()
                except ReaderUnavailable as exc:
                    if fatal is None:
                        fatal = exc
                else:
                    yield chunk, result
                if fatal is None and next_idx < len(chunk_list):
                    if stagger_s > 0:
                        pause_fn(stagger_s)
                    nxt = chunk_list[next_idx]
                    pending[pool.submit(worker, nxt)] = nxt
                    next_idx += 1

    if fatal is not None:
        raise fatal


# ---------------------------------------------------------------------------
# the report
# ---------------------------------------------------------------------------


def note(reader: str, counts: Dict[str, Any], skipped: str = "") -> None:
    """A reader's own account of its run, for its line in the report: its
    counts (read, cached, left pending; for the second reading, confirmed
    and refused) and, when it called no model, why. A reader with neither
    did not run, and gets no line from it."""
    counts = {k: v for k, v in counts.items() if isinstance(v, int)}
    if not counts and not skipped:
        return
    record = RUN.record(reader)
    record["counts"] = counts
    if skipped:
        record["skipped"] = skipped


def report() -> Dict[str, Any]:
    """The run so far: per reader, its calls, time, the models that answered
    and the ones that failed with why, and its counts; and the models set
    aside for the rest of the run."""
    readers = {}
    for name, record in RUN.readers.items():
        readers[name] = {
            **record,
            "seconds": round(record["seconds"], 1),
            "answered": dict(sorted(record["answered"].items())),
            "failed": dict(sorted(record["failed"].items())),
        }
    return {"readers": readers, "set_aside": dict(sorted(RUN.failed.items()))}


def summary() -> str:
    """The report in a line, for the run log: each reader's calls, the models
    that answered them and every one that failed them, with why, then the
    models still set aside. A model that failed and later answered is no
    longer set aside, and its failure is still told here."""
    run = report()
    parts = []
    for name, r in run["readers"].items():
        if not r["calls"]:
            continue
        served = ", ".join(f"{m} ×{n}" for m, n in r["answered"].items()) or "none"
        part = f"{name} {r['calls']} call(s) in {r['seconds']}s by {served}"
        if r["failed"]:
            part += ", failed: " + ", ".join(
                f"{m} ×{f['count']} ({f['reason'][:120]})"
                for m, f in r["failed"].items()
            )
        parts.append(part)
    text = " | ".join(parts) or "no reader called a model"
    if run["set_aside"]:
        text += " | set aside: " + ", ".join(run["set_aside"])
    return text
