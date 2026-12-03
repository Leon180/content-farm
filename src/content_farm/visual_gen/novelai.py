"""NovelAI image client with guards against accidental or repeated paid calls.

Adapted from the NovelAI client in the ``hit`` project (payload shape, zip
response, subscription check). Guards, all enforced before any image request:

- a per-run cap (``max_images``, never above ``HARD_CAP``) and a daily cap
  across runs (``DAILY_CAP``, counted from the ledger, failed calls included);
- a free-tier check: Opus tier, battery above 0%, at most ``FREE_AREA`` pixels,
  ``FREE_STEPS`` steps and one sample, else refused unless ``allow_anlas``;
- a ledger keyed by the payload hash, so the same request never runs twice
  (seeds are derived from the prompt, so re-running a job is a no-op);
- a lock file, so two runs can't overlap; one request at a time with a pause;
- the Anlas balance is re-read after every image; any drop stops the batch
  (unless ``allow_anlas``), so a wrong free-tier assumption costs one image at most;
- the first failure stops the batch (no retries); dry-run sends nothing.

Inpainting (``Job.inpaint``) uses the ``infill`` action with the ``-inpainting``
model variant; the field names follow the community SDKs (NovelAI publishes no
spec), so a wrong guess fails with an HTTP error instead of generating.

The token comes from ``NOVELAI_TOKEN`` or a ``NOVELAI_TOKEN=`` line in a token
file and never appears in logs or errors.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import io
import json
import os
import time
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, Field, model_validator

IMAGE_URL = "https://image.novelai.net/ai/generate-image"
ACCOUNT_URL = "https://image.novelai.net/user/subscription"
MODEL = "nai-diffusion-5-full"
USER_AGENT = "content-farm/1.0 (personal NovelAI API client)"
QUALITY_SUFFIX = ", very aesthetic, masterpiece, no text"
UC_PRESET = ("lowres, artistic error, film grain, scan artifacts, worst quality, bad quality, jpeg artifacts, "
             "very displeasing, chromatic aberration, dithering, halftone, screentone, multiple views, logo, "
             "too many watermarks, negative space, blank page")
HARD_CAP = 8
DAILY_CAP = 48  # raised from 24 on 2026-12-03 at the user's request; Opus free tier has no count limit
OPUS_TIER = 3
FREE_AREA = 1024 * 1024
FREE_STEPS = 28
LOCK_NAME = ".novelai.lock"

Transport = Callable[..., bytes]


class NovelAIError(RuntimeError):
    """A refused or failed NovelAI request; the message never contains the token."""


class Inpaint(BaseModel):
    """Repaint the white area of ``mask`` (same size as ``image``) and keep the rest."""

    image: Path
    mask: Path
    strength: float = Field(1.0, gt=0, le=1)


class Job(BaseModel):
    """One prompt, rendered ``count`` times with prompt-derived (or explicit) seeds."""

    name: str = Field(pattern=r"^[A-Za-z0-9_-]{1,40}$")
    base: str = Field(min_length=1)
    character: str = ""
    uc: str = ""
    character_uc: str = ""
    width: int = Field(832, ge=64, le=2048, multiple_of=64)
    height: int = Field(1216, ge=64, le=2048, multiple_of=64)
    steps: int = Field(FREE_STEPS, ge=1, le=50)
    scale: float = Field(7.0, ge=0, le=20)
    cfg_rescale: float = Field(0.5, ge=0, le=1)
    count: int = Field(1, ge=1, le=HARD_CAP)
    seeds: list[int] | None = None
    inpaint: Inpaint | None = None

    @model_validator(mode="after")
    def _seeds_match_count(self) -> Job:
        if self.seeds is not None and len(self.seeds) != self.count:
            raise ValueError(f"seeds has {len(self.seeds)} entries but count is {self.count}")
        return self


@dataclass(frozen=True)
class Result:
    seed: int
    status: str  # generated | duplicate | capped | dry-run
    path: Path | None = None


def today() -> str:
    return dt.date.today().isoformat()


def load_token(token_file: Path) -> str:
    token = os.environ.get("NOVELAI_TOKEN", "").strip()
    if not token and token_file.is_file():
        for line in token_file.read_text(encoding="utf-8").splitlines():
            if line.startswith("NOVELAI_TOKEN="):
                token = line.split("=", 1)[1].strip()
    if not token:
        raise NovelAIError(f"no token: set NOVELAI_TOKEN or put NOVELAI_TOKEN= in {token_file}")
    return token


def http_transport(url: str, token: str, body: dict | None = None) -> bytes:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET", headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json", "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=180) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        raise NovelAIError(f"NovelAI HTTP {error.code}: {error.read().decode('utf-8', 'replace')[:300]}") from None
    except urllib.error.URLError as error:
        raise NovelAIError(f"cannot reach NovelAI: {error.reason}") from None


def job_seeds(job: Job) -> list[int]:
    if job.seeds is not None:
        return list(job.seeds)
    text = f"{job.base}|{job.character}|{job.uc}|{job.character_uc}"
    return [int(hashlib.sha256(f"{text}|{i}".encode()).hexdigest()[:8], 16) for i in range(job.count)]


def build_payload(job: Job, seed: int) -> dict:
    base = job.base + QUALITY_SUFFIX
    uc = f"{UC_PRESET}, {job.uc}" if job.uc else UC_PRESET
    center = {"x": 0.5, "y": 0.5}
    chars = [{"prompt": job.character, "uc": job.character_uc, "center": center, "enabled": True}] if job.character else []
    params = {
        "params_version": 3, "width": job.width, "height": job.height, "n_samples": 1, "seed": seed,
        "steps": job.steps, "scale": job.scale, "cfg_rescale": job.cfg_rescale,
        "sampler": "k_euler_ancestral", "noise_schedule": "karras", "qualityToggle": True, "ucPreset": 2,
        "negative_prompt": uc, "prefer_brownian": True, "deliberate_euler_ancestral_bug": False,
        "dynamic_thresholding": False, "legacy": False, "legacy_v3_extend": False,
        "characterPrompts": chars,
        "v4_prompt": {"caption": {"base_caption": base, "char_captions": [
            {"char_caption": c["prompt"], "centers": [center]} for c in chars]},
            "use_coords": False, "use_order": True},
        "v4_negative_prompt": {"caption": {"base_caption": uc, "char_captions": [
            {"char_caption": c["uc"], "centers": [center]} for c in chars]}, "legacy_uc": False},
    }
    if job.inpaint is None:
        return {"input": base, "model": MODEL, "action": "generate", "parameters": params}
    return {"input": base, "model": f"{MODEL}-inpainting", "action": "infill",
            "parameters": {**params, **inpaint_params(job.inpaint, seed)}}


def _b64(path: Path) -> str:
    if not path.is_file():
        raise NovelAIError(f"inpaint input not found: {path}")
    return base64.b64encode(path.read_bytes()).decode()


def inpaint_params(inpaint: Inpaint, seed: int) -> dict:
    return {"image": _b64(inpaint.image), "mask": _b64(inpaint.mask), "add_original_image": True,
            "inpaintImg2ImgStrength": inpaint.strength, "strength": 0.7, "noise": 0.0,
            "extra_noise_seed": seed, "color_correct": False}


def request_key(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]


def extract_png(body: bytes) -> bytes:
    if body[:8] == b"\x89PNG\r\n\x1a\n":
        return body
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            name = next(n for n in archive.namelist() if n.endswith(".png"))
            return archive.read(name)
    except (zipfile.BadZipFile, StopIteration):
        raise NovelAIError("NovelAI returned no PNG") from None


def account_summary(raw: bytes) -> dict:
    data = json.loads(raw)
    steps = data.get("trainingStepsLeft", {})
    anlas = (steps.get("fixedTrainingStepsLeft") or 0) + (steps.get("purchasedTrainingSteps") or 0)
    return {"tier": data.get("tier"), "usage_percent": data.get("usage", {}).get("percent"), "anlas": anlas}


def costs_anlas(job: Job, account: dict) -> list[str]:
    """Reasons this job would spend Anlas; empty when it fits the Opus free generation."""
    reasons = []
    if account.get("tier") != OPUS_TIER:
        reasons.append(f"tier {account.get('tier')} is not Opus")
    if not account.get("usage_percent"):
        reasons.append("the free-generation battery is at 0%")
    if job.width * job.height > FREE_AREA:
        reasons.append(f"{job.width}x{job.height} exceeds the free area of 1024x1024 pixels")
    if job.steps > FREE_STEPS:
        reasons.append(f"{job.steps} steps exceeds {FREE_STEPS}")
    return reasons


class Ledger:
    """Append-only JSONL record of every image request (generated or failed)."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def entries(self) -> list[dict]:
        if not self.path.is_file():
            return []
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def append(self, entry: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


@dataclass
class Runner:
    out_dir: Path
    ledger: Ledger
    token: str
    transport: Transport = http_transport
    max_images: int = 4
    allow_anlas: bool = False
    dry_run: bool = False
    pause: float = 2.0
    lock_dir: Path | None = None  # share one lock (and ledger) across jobs; defaults to out_dir

    def run(self, job: Job) -> list[Result]:
        if self.dry_run:
            for seed in job_seeds(job):
                build_payload(job, seed)  # validates inputs (e.g. inpaint files) without sending
            return [Result(seed, "dry-run") for seed in job_seeds(job)]
        self.out_dir.mkdir(parents=True, exist_ok=True)
        lock_dir = self.lock_dir or self.out_dir
        lock_dir.mkdir(parents=True, exist_ok=True)
        lock = lock_dir / LOCK_NAME
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            raise NovelAIError(f"another NovelAI run holds {lock}; delete it if no run is active") from None
        try:
            os.write(fd, str(os.getpid()).encode())
            return self._run_locked(job)
        finally:
            os.close(fd)
            lock.unlink(missing_ok=True)

    def _run_locked(self, job: Job) -> list[Result]:
        account = account_summary(self.transport(ACCOUNT_URL, self.token))
        reasons = costs_anlas(job, account)
        if reasons and not self.allow_anlas:
            raise NovelAIError("refusing, this would spend Anlas: " + "; ".join(reasons))
        entries = self.ledger.entries()
        done = {e["key"] for e in entries if e.get("status") == "generated"}
        used_today = sum(1 for e in entries if e.get("date") == today())
        budget = min(self.max_images, HARD_CAP, DAILY_CAP - used_today)
        results: list[Result] = []
        for seed in job_seeds(job):
            payload = build_payload(job, seed)
            key = request_key(payload)
            if key in done:
                results.append(Result(seed, "duplicate"))
            elif budget <= 0:
                results.append(Result(seed, "capped"))
            else:
                if any(r.status == "generated" for r in results):
                    time.sleep(self.pause)
                results.append(self._generate(job, seed, payload, key))
                budget -= 1
                account = self._check_spend(account)
        return results

    def _check_spend(self, before: dict) -> dict:
        after = account_summary(self.transport(ACCOUNT_URL, self.token))
        spent = before["anlas"] - after["anlas"]
        if spent > 0 and not self.allow_anlas:
            raise NovelAIError(f"the last image spent {spent} Anlas; stopping the batch")
        return after

    def _generate(self, job: Job, seed: int, payload: dict, key: str) -> Result:
        entry = {"key": key, "job": job.name, "seed": seed, "date": today(),
                 "time": dt.datetime.now().isoformat(timespec="seconds")}
        try:
            png = extract_png(self.transport(IMAGE_URL, self.token, payload))
        except NovelAIError as error:
            self.ledger.append({**entry, "status": "failed", "error": str(error)[:200]})
            raise
        path = self.out_dir / f"{job.name}_s{seed}.png"
        path.write_bytes(png)
        self.ledger.append({**entry, "status": "generated", "file": path.name})
        return Result(seed, "generated", path)
