"""운영 쓰기 토큰 부트스트랩은 비밀값을 출력하지 않고 재실행에 안전해야 한다."""

import importlib.util
import os
from pathlib import Path

import pytest


def _module():
    path = Path(__file__).parents[2] / "scripts" / "set-forest-admin-write-token.py"
    if not path.exists():
        path = Path("/app/scripts/set-forest-admin-write-token.py")
    spec = importlib.util.spec_from_file_location("set_forest_admin_write_token", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_admin_write_token_bootstrap_is_atomic_idempotent_and_quiet(tmp_path, monkeypatch, capsys):
    module = _module()
    env = tmp_path / ".env.prod"
    env.write_text("FOREST_UI_PASSWORD=fixture-ui-password\n", encoding="utf-8")
    module.ENV_PATH = env
    module.BACKUP_DIR = tmp_path / "backups"
    # 호스트 이름과 무관하다(운영은 Odroid, 시험은 CI runner). 실행 사용자 소유 일반 파일이면 진행한다.
    module.main()
    lines = env.read_text(encoding="utf-8").splitlines()
    token = next(line.partition("=")[2] for line in lines if line.startswith("FOREST_ADMIN_WRITE_TOKEN="))
    assert len(token) >= 32
    assert token not in capsys.readouterr().out
    assert os.stat(env).st_mode & 0o777 == 0o600
    backups = list(module.BACKUP_DIR.glob("*.bak"))
    assert len(backups) == 1
    assert os.stat(backups[0]).st_mode & 0o777 == 0o600
    module.main()
    assert env.read_text(encoding="utf-8").count("FOREST_ADMIN_WRITE_TOKEN=") == 1
    assert len(list(module.BACKUP_DIR.glob("*.bak"))) == 1


def test_admin_write_token_bootstrap_rejects_a_symlinked_env(tmp_path):
    module = _module()
    module.ENV_PATH = tmp_path / ".env.prod"
    module.ENV_PATH.write_text("FOREST_UI_PASSWORD=fixture-ui-password\n", encoding="utf-8")
    target = module.ENV_PATH
    module.ENV_PATH = tmp_path / "linked.env.prod"
    module.ENV_PATH.symlink_to(target)
    module.BACKUP_DIR = tmp_path / "backups"
    with pytest.raises(SystemExit, match="심볼릭 링크"):
        module.main()
    assert "FOREST_ADMIN_WRITE_TOKEN" not in target.read_text(encoding="utf-8")
    assert not module.BACKUP_DIR.exists()


def test_admin_write_token_bootstrap_rejects_an_env_owned_by_another_user(tmp_path, monkeypatch):
    module = _module()
    module.ENV_PATH = tmp_path / ".env.prod"
    module.ENV_PATH.write_text("OWNED=fixture\n", encoding="utf-8")
    module.BACKUP_DIR = tmp_path / "backups"
    monkeypatch.setattr(module.os, "getuid", lambda: os.stat(module.ENV_PATH).st_uid + 1)
    with pytest.raises(SystemExit, match="소유"):
        module.main()
    assert module.ENV_PATH.read_text(encoding="utf-8") == "OWNED=fixture\n"
