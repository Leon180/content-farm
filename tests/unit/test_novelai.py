"""NovelAI client guards: payload, token, ledger dedupe, caps, free-tier checks (no network)."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest

from content_farm.visual_gen import novelai as nai

PNG = b"\x89PNG\r\n\x1a\n" + b"fake"


def _job(**over) -> nai.Job:
    base = {"name": "leon", "base": "1girl, solo", "character": "black hair", "uc": "lowres",
            "character_uc": "", "width": 832, "height": 1216, "count": 2}
    return nai.Job.model_validate({**base, **over})


def _free_account(percent: int = 80) -> dict:
    return {"tier": 3, "usage_percent": percent}


class FakeTransport:
    def __init__(self, body: bytes = PNG, account: dict | None = None) -> None:
        self.calls: list[dict | None] = []
        self.body = body
        self.account = account or {"tier": 3, "usage": {"percent": 80}}

    def __call__(self, url: str, token: str, body: dict | None = None) -> bytes:
        self.calls.append(body)
        if url == nai.ACCOUNT_URL:
            return json.dumps(self.account).encode()
        return self.body


def _runner(tmp_path: Path, transport: FakeTransport, **over) -> nai.Runner:
    opts = {"out_dir": tmp_path / "out", "ledger": nai.Ledger(tmp_path / "ledger.jsonl"),
            "token": "secret-token", "transport": transport, "max_images": 4, "pause": 0.0}
    return nai.Runner(**{**opts, **over})


def test_payload_matches_web_ui_shape() -> None:
    payload = nai.build_payload(_job(), seed=7)
    params = payload["parameters"]
    assert payload["model"] == nai.MODEL and payload["action"] == "generate"
    assert params["seed"] == 7 and params["n_samples"] == 1 and params["steps"] == 28
    assert payload["input"].endswith(nai.QUALITY_SUFFIX)
    assert params["v4_prompt"]["caption"]["char_captions"][0]["char_caption"] == "black hair"
    assert params["negative_prompt"].startswith(nai.UC_PRESET)


def test_seeds_are_deterministic_per_prompt_and_index() -> None:
    job = _job()
    assert nai.job_seeds(job) == nai.job_seeds(job)
    assert len(set(nai.job_seeds(job))) == 2
    assert nai.job_seeds(_job(seeds=[1, 2])) == [1, 2]
    assert nai.job_seeds(_job(character="red hair")) != nai.job_seeds(job)


def test_job_rejects_unsafe_or_oversized_requests() -> None:
    with pytest.raises(ValueError):
        _job(count=0)
    with pytest.raises(ValueError):
        _job(count=nai.HARD_CAP + 1)
    with pytest.raises(ValueError):
        _job(width=830)  # not a multiple of 64
    with pytest.raises(ValueError):
        _job(seeds=[1])  # count mismatch


def test_free_tier_check() -> None:
    assert nai.costs_anlas(_job(), _free_account()) == []
    reasons = nai.costs_anlas(_job(width=1024, height=1536), _free_account())
    assert any("1024" in r or "area" in r for r in reasons)
    assert nai.costs_anlas(_job(), _free_account(0))
    assert nai.costs_anlas(_job(), {"tier": 1, "usage_percent": 50})


def test_load_token_env_then_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NOVELAI_TOKEN", " abc ")
    assert nai.load_token(tmp_path / "missing") == "abc"
    monkeypatch.delenv("NOVELAI_TOKEN")
    token_file = tmp_path / "novelai.env"
    token_file.write_text("OTHER=1\nNOVELAI_TOKEN=xyz\n")
    assert nai.load_token(token_file) == "xyz"
    with pytest.raises(nai.NovelAIError, match="NOVELAI_TOKEN"):
        nai.load_token(tmp_path / "missing")


def test_extract_png_from_zip_or_raw() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("image_0.png", PNG)
    assert nai.extract_png(buf.getvalue()) == PNG
    assert nai.extract_png(PNG) == PNG
    with pytest.raises(nai.NovelAIError):
        nai.extract_png(b"not an image")


def test_run_generates_logs_and_never_repeats(tmp_path: Path) -> None:
    transport = FakeTransport()
    runner = _runner(tmp_path, transport)
    first = runner.run(_job())
    assert [r.status for r in first] == ["generated", "generated"]
    assert all(r.path and r.path.read_bytes() == PNG for r in first)
    image_calls = [c for c in transport.calls if c is not None]
    assert len(image_calls) == 2
    again = _runner(tmp_path, transport).run(_job())
    assert [r.status for r in again] == ["duplicate", "duplicate"]
    assert len([c for c in transport.calls if c is not None]) == 2


def test_run_respects_per_run_cap(tmp_path: Path) -> None:
    transport = FakeTransport()
    results = _runner(tmp_path, transport, max_images=1).run(_job(count=3))
    assert [r.status for r in results] == ["generated", "capped", "capped"]


def test_run_refuses_paid_requests_unless_allowed(tmp_path: Path) -> None:
    transport = FakeTransport(account={"tier": 3, "usage": {"percent": 0}})
    with pytest.raises(nai.NovelAIError, match="Anlas"):
        _runner(tmp_path, transport).run(_job())
    assert [c for c in transport.calls if c is not None] == []
    results = _runner(tmp_path, transport, allow_anlas=True).run(_job(count=1))
    assert results[0].status == "generated"


def test_dry_run_sends_nothing(tmp_path: Path) -> None:
    transport = FakeTransport()
    results = _runner(tmp_path, transport, dry_run=True).run(_job())
    assert [r.status for r in results] == ["dry-run", "dry-run"]
    assert transport.calls == []
    assert not (tmp_path / "ledger.jsonl").exists()


def test_failure_stops_the_batch_and_is_logged(tmp_path: Path) -> None:
    class Boom(FakeTransport):
        def __call__(self, url, token, body=None):
            if url == nai.ACCOUNT_URL:
                return super().__call__(url, token, body)
            self.calls.append(body)
            raise nai.NovelAIError("HTTP 500")

    transport = Boom()
    with pytest.raises(nai.NovelAIError, match="500"):
        _runner(tmp_path, transport).run(_job())
    assert len([c for c in transport.calls if c is not None]) == 1
    entries = nai.Ledger(tmp_path / "ledger.jsonl").entries()
    assert entries[0]["status"] == "failed"


def test_lock_blocks_a_second_concurrent_run(tmp_path: Path) -> None:
    lock = tmp_path / "out" / nai.LOCK_NAME
    lock.parent.mkdir(parents=True)
    lock.write_text("123")
    with pytest.raises(nai.NovelAIError, match="another"):
        _runner(tmp_path, FakeTransport()).run(_job())


def test_daily_cap_counts_previous_runs(tmp_path: Path) -> None:
    ledger = nai.Ledger(tmp_path / "ledger.jsonl")
    for i in range(nai.DAILY_CAP):
        ledger.append({"key": f"k{i}", "status": "generated", "date": nai.today()})
    results = _runner(tmp_path, FakeTransport(), ledger=ledger).run(_job(count=1))
    assert results[0].status == "capped"


def test_token_never_in_error_messages(tmp_path: Path) -> None:
    def transport(url, token, body=None):
        raise nai.NovelAIError("HTTP 401: unauthorized")

    with pytest.raises(nai.NovelAIError) as info:
        _runner(tmp_path, transport).run(_job())
    assert "secret-token" not in str(info.value)


def test_inpaint_payload_uses_infill_and_inputs(tmp_path: Path) -> None:
    (tmp_path / "i.png").write_bytes(PNG)
    (tmp_path / "m.png").write_bytes(b"mask")
    job = _job(inpaint={"image": tmp_path / "i.png", "mask": tmp_path / "m.png", "strength": 0.8})
    payload = nai.build_payload(job, seed=5)
    params = payload["parameters"]
    assert payload["action"] == "infill" and payload["model"] == nai.MODEL + "-inpainting"
    assert params["mask"] == "bWFzaw==" and params["add_original_image"] is True
    assert params["inpaintImg2ImgStrength"] == 0.8 and params["extra_noise_seed"] == 5
    missing = _job(inpaint={"image": tmp_path / "nope.png", "mask": tmp_path / "m.png"})
    with pytest.raises(nai.NovelAIError, match="not found"):
        nai.build_payload(missing, seed=1)


def test_anlas_drop_stops_the_batch(tmp_path: Path) -> None:
    class Spending(FakeTransport):
        balance = 1000

        def __call__(self, url, token, body=None):
            if url == nai.IMAGE_URL:
                self.balance -= 20
            self.account = {"tier": 3, "usage": {"percent": 80},
                            "trainingStepsLeft": {"fixedTrainingStepsLeft": self.balance}}
            return super().__call__(url, token, body)

    transport = Spending()
    with pytest.raises(nai.NovelAIError, match="spent 20 Anlas"):
        _runner(tmp_path, transport).run(_job(count=3))
    assert len([c for c in transport.calls if c is not None]) == 1
    results = _runner(tmp_path, Spending(), allow_anlas=True).run(_job(count=3))
    assert [r.status for r in results] == ["duplicate", "generated", "generated"]


def test_shared_ledger_dedupes_and_caps_across_job_folders(tmp_path: Path) -> None:
    shared = nai.Ledger(tmp_path / "state" / "ledger.jsonl")
    first = _runner(tmp_path, FakeTransport(), out_dir=tmp_path / "a", ledger=shared, lock_dir=tmp_path / "state")
    first.run(_job(count=1))
    again = _runner(tmp_path, FakeTransport(), out_dir=tmp_path / "b", ledger=shared, lock_dir=tmp_path / "state")
    assert again.run(_job(count=1))[0].status == "duplicate"
    assert not (tmp_path / "state" / nai.LOCK_NAME).exists()
