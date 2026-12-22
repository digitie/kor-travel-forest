"""Forest OpenAPI CLI의 경로 개수와 읽기 전용 검사를 검증한다."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest


def test_export_and_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    script = next(
        parent / "scripts/export_openapi.py"
        for parent in Path(__file__).resolve().parents[1:3]
        if (parent / "scripts/export_openapi.py").is_file()
    )
    spec = importlib.util.spec_from_file_location("forest_export_openapi", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setattr(sys, "path", sys.path.copy())
    spec.loader.exec_module(module)
    target = tmp_path / "openapi.json"
    monkeypatch.setattr(module, "OUTPUT_PATH", target)
    assert module.main(["--check"]) == 1
    assert not target.exists()
    missing = capsys.readouterr().err
    assert f"{target} is stale" in missing
    assert module.main([]) == 0
    content = target.read_bytes()
    paths = json.loads(content)["paths"]
    assert paths and content.endswith(b"}\n")
    assert capsys.readouterr().out == f"wrote {target} ({len(paths)} paths)\n"
    assert module.main(["--check"]) == 0
    assert capsys.readouterr().out == f"{target} is up to date\n"
    target.write_bytes(content[:-1])
    assert module.main(["--check"]) == 1
    assert capsys.readouterr().err == missing
    assert target.read_bytes() == content[:-1]
