import json
import re
import subprocess
import sys
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))

from fastapi.testclient import TestClient

from app.db import DB_PATH
from app.main import create_app
from app.scenarios import replay_scenario, reset_database


_SECRET_PATTERNS = (
    re.compile(
        r"""(?im)\b(?:api[_-]?key|client[_-]?secret|secret|password|passwd|access[_-]?token|private[_-]?key)\b\s*[:=]\s*(['"])(?!your[_ -]?|example|changeme|placeholder)[^'"\r\n]{8,}\1"""
    ),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
)
_BANNED_WORDING = ("theft", "fraud", "illegal use proven", "confirmed leak")


def run_tests() -> None:
    print("Running pytest tests/...")
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/"],
        cwd=ROOT_DIR,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(f"pytest tests/ failed with exit code {result.returncode}")
    print("PASS: pytest tests/")


def verify_scenario_b() -> None:
    reset_database(DB_PATH)
    result = replay_scenario("B", DB_PATH, fallback_mode=False)
    detail = result["details"]
    dma = detail["dma"]
    assert detail["raw_report_count"] == 10, detail
    assert detail["unique_report_count"] == 6, detail
    assert dma["policy_action"] == "verification_first", dma
    assert dma["review_required"] is True, dma
    print("PASS: Scenario B raw/unique counts, verification_first, and review flag")


def verify_scenario_c() -> None:
    reset_database(DB_PATH)
    result = replay_scenario("C", DB_PATH, fallback_mode=False)
    dmas = result["details"]["dmas"]
    gul = dmas["DMA-GUL-014"]
    mdp = dmas["DMA-MDP-007"]
    dhn = dmas["DMA-DHN-003"]
    assert gul["pressure_feed_status"] == "stale" and gul["rank_frozen"], gul
    assert "hydraulic_offline" in mdp["role_gaps"], mdp
    assert mdp["pressure_feed_status"] == "offline", mdp
    assert dhn["pressure_feed_status"] == "live", dhn
    print("PASS: Scenario C stale/frozen, hydraulic role gap, and live-feed checks")


def scan_for_secrets() -> None:
    findings: list[str] = []
    for path in sorted((ROOT_DIR / "app").rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for line_number, line in enumerate(text.splitlines(), start=1):
            if any(pattern.search(line) for pattern in _SECRET_PATTERNS):
                findings.append(f"{path.relative_to(ROOT_DIR)}:{line_number}")
    if findings:
        raise RuntimeError("Potential hard-coded secrets: " + ", ".join(findings))
    print("PASS: no hard-coded secret patterns found under app/")


def verify_safe_queue_wording() -> None:
    application = create_app(DB_PATH)
    application.state.fallback_mode = False
    with TestClient(application) as client:
        response = client.get("/api/queue")
    response.raise_for_status()
    encoded = json.dumps(response.json(), ensure_ascii=False).casefold()
    matches = [word for word in _BANNED_WORDING if word in encoded]
    if matches:
        raise RuntimeError(f"Queue contains banned wording: {matches}")
    print("PASS: /api/queue contains no banned wording")


def main() -> None:
    try:
        run_tests()
        verify_scenario_b()
        verify_scenario_c()
        scan_for_secrets()
        verify_safe_queue_wording()
    finally:
        print("Restoring clean demo baseline...")
        reset_database(DB_PATH)
    print("Pre-demo verification passed; baseline is ready.")


if __name__ == "__main__":
    main()
