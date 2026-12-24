"""배포 staging은 실제 경로·장치·mount 증거를 모두 요구한다."""
import importlib.util
from pathlib import Path
import subprocess

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND if (BACKEND / "scripts").is_dir() else BACKEND.parent
spec = importlib.util.spec_from_file_location("deploy_storage", ROOT / "scripts/prepare-deploy-storage.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


@pytest.fixture
def storage(tmp_path, monkeypatch):
    disk = tmp_path / "disk"
    app = disk / "app"
    build = disk / "build"
    app.mkdir(parents=True)
    build.mkdir(mode=0o700)
    (app / ".env.prod").write_text("FIXTURE=1\n")
    disk.chmod(0o755)
    link = tmp_path / "approved"
    link.symlink_to(app, target_is_directory=True)
    original_stat = Path.stat

    def stat(path, *args, **kwargs):
        result = original_stat(path, *args, **kwargs)
        # 디렉터리/권한 확인은 실제 파일, 장치번호만 합성한다.
        values = list(result)
        values[2] = 2
        return type(result)(values)

    monkeypatch.setattr(Path, "stat", stat)
    monkeypatch.setattr(module.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, "/dev/mapper/ubuntu--vg-ubuntu--lv\n", ""))
    return link, build


def test_symlink_checkout_on_the_root_disk_is_accepted(storage):
    assert module.validate_storage(*storage) == storage[1]


@pytest.mark.parametrize("escape", ["app", "build", "env"])
def test_other_device_is_rejected(storage, tmp_path, monkeypatch, escape):
    app, build = storage
    outside = tmp_path / "outside"
    outside.mkdir(mode=0o700)
    (outside / ".env.prod").write_text("FIXTURE=1")
    original = Path.stat
    def other_device(path, *args, **kwargs):
        result = original(path, *args, **kwargs)
        values = list(result)
        if path == outside or path.is_relative_to(outside):
            values[2] = 3
        return type(result)(values)
    monkeypatch.setattr(Path, "stat", other_device)
    if escape == "app":
        app.unlink()
        app.symlink_to(outside, target_is_directory=True)
    elif escape == "env":
        target = outside / ".env.prod"
        target.write_text("FIXTURE=1")
        (app / ".env.prod").unlink()
        (app / ".env.prod").symlink_to(target)
    else:
        build.rmdir()
        build.symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="device"):
        module.validate_storage(app, build)


@pytest.mark.parametrize("source", ["tmpfs\n", "overlay\n", "nas:/export\n", ""])
def test_non_block_device_mount_is_rejected(storage, monkeypatch, source):
    monkeypatch.setattr(module.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, source, ""))
    with pytest.raises(ValueError, match="block device"):
        module.validate_storage(*storage)


def test_check_only_creates_nothing_and_creation_is_owned(storage, monkeypatch):
    app, build = storage
    monkeypatch.setattr(module, "APP", app)
    monkeypatch.setattr(module, "BUILD", build)
    assert module.main(["--app-dir", str(app), "--check-only"]) == 0
    assert list(build.iterdir()) == []
    assert module.main(["--app-dir", str(app)]) == 0
    children = list(build.iterdir())
    assert len(children) == 1 and children[0].name.startswith("forest-deploy.")
    assert children[0].stat().st_mode & 0o777 == 0o700


def test_unapproved_directory_is_rejected_before_any_creation(tmp_path):
    assert module.main(["--app-dir", str(tmp_path)]) == 2
    assert list(tmp_path.iterdir()) == []


def test_remote_working_directory_guard_accepts_only_resolved_checkout(tmp_path):
    script = (ROOT / "scripts/deploy-prod-remote.sh").read_text()
    start = script.index('if [[ "$(pwd -P)"')
    block = script[start:script.index("\nfi", start) + 3]
    actual = tmp_path / "disk-app"
    actual.mkdir()
    (actual / ".env.prod").write_text("FIXTURE=1\n")
    link = tmp_path / "approved"
    link.symlink_to(actual, target_is_directory=True)
    env = {"PATH": "/usr/bin:/bin", "REMOTE_APP_DIR": str(link), "REMOTE_ENV_FILE": ".env.prod"}
    good = subprocess.run(["bash", "-c", block], cwd=actual, env=env, capture_output=True, text=True)
    assert good.returncode == 0
    bad = subprocess.run(["bash", "-c", block], cwd=tmp_path, env=env, capture_output=True, text=True)
    assert bad.returncode == 2


def test_remote_archive_and_extract_never_use_system_tmp():
    backend = (ROOT / "scripts/deploy-prod.sh").read_text()
    admin = (ROOT / "scripts/deploy-forest-admin-prod.sh").read_text()
    assert 'REMOTE_ARCHIVE="/tmp/' not in backend
    assert 'remote_archive="/tmp/' not in admin
    assert "mktemp -d /tmp/" not in backend + admin
    assert "prepare-deploy-storage.py" in backend and "prepare-deploy-storage.py" in admin
    assert r"/home/digitie/apps/\.kor-travel-forest-build/forest-deploy" in backend + admin
    assert "/mnt/media" not in backend + admin



def test_bind_mount_checkout_is_accepted(storage, tmp_path):
    app, build = storage
    bound = tmp_path / "bound-app"
    bound.mkdir()
    (bound / ".env.prod").write_text("FIXTURE=1")
    app.unlink()
    app.symlink_to(bound, target_is_directory=True)
    assert module.validate_storage(app, build) == build


@pytest.mark.parametrize("mode", [0o775, 0o757])
def test_parent_directory_writable_by_others_is_rejected(storage, mode, capsys, monkeypatch):
    app, build = storage
    build.parent.chmod(mode)
    monkeypatch.setattr(module, "APP", app)
    monkeypatch.setattr(module, "BUILD", build)
    assert module.main(["--app-dir", str(app)]) == 2
    assert "reason=parent directory writable" in capsys.readouterr().err
    assert list(build.iterdir()) == []


def test_symlinked_staging_path_is_rejected(storage, tmp_path):
    app, build = storage
    link = tmp_path / "linked-build"
    link.symlink_to(build, target_is_directory=True)
    with pytest.raises(ValueError, match="symlinked staging"):
        module.validate_storage(app, link)


def test_only_a_private_regular_lock_is_accepted(storage, tmp_path):
    lock = storage[1] / module.LOCK
    lock.touch()
    for mode in (0o600, 0o644):
        lock.chmod(mode)
        assert module.validate_storage(*storage) == storage[1]
    for mode in (0o664, 0o646):
        lock.chmod(mode)
        with pytest.raises(ValueError, match="deploy lock writable"):
            module.validate_storage(*storage)
    lock.unlink()
    lock.symlink_to(tmp_path / "missing")
    with pytest.raises(ValueError, match="unsafe deploy lock"):
        module.validate_storage(*storage)


@pytest.mark.parametrize(("name", "variable"), [("deploy-prod.sh", "RELEASE_LOCK_PATH"),
                                                ("deploy-forest-admin-prod.sh", "release_lock_path"),
                                                ("deploy-prod-remote.sh", "release_lock_path")])
def test_new_lock_is_private_and_the_umask_is_restored(tmp_path, name, variable):
    source = (ROOT / "scripts" / name).read_text()
    assert module.LOCK in source
    start = source.index('previous_umask="$(umask)"')
    block = source[start:source.index("\n", source.index('umask "${previous_umask}"'))]
    lock = tmp_path / "lock"
    result = subprocess.run(["bash", "-c", f'set -eu; umask 0002; {variable}="$1"; {block}\numask', "_", str(lock)],
                            capture_output=True, text=True, check=True)
    assert lock.stat().st_mode & 0o777 == 0o600
    assert result.stdout.strip() == "0002"


@pytest.mark.parametrize("linked", [False, True])
def test_actual_remote_lock_block_preserves_parent_lock(tmp_path, linked):
    source = (ROOT / "scripts/deploy-prod-remote.sh").read_text()
    start = source.index('if [[ "$(readlink -f "/proc/')
    end = source.index("\n", source.index("flock -n 9", start))
    block = source[start:end]
    real = tmp_path / "actual"
    real.mkdir()
    build = tmp_path / "build"
    if linked:
        build.symlink_to(real, target_is_directory=True)
    else:
        build.mkdir(mode=0o700)
    lock = build / ".lock"
    child = tmp_path / "child.sh"
    child.write_text('release_lock_path="$1"\n' + block + "\n")
    # 자식 실행 뒤 status를 읽어 부모 shell이 exec 최적화로 사라지지 않게 한다.
    command = 'exec 9>"$1"; flock -n 9 || exit 91; bash "$2" "$1"; status=$?; exit "$status"'
    result = subprocess.run(["bash", "-c", command, "_", str(lock), str(child)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr

@pytest.mark.parametrize("mode", [0o755, 0o770])
def test_shared_or_public_staging_root_is_rejected(storage, mode):
    storage[1].chmod(mode)
    with pytest.raises(ValueError, match="owner or mode"):
        module.validate_storage(*storage)

def test_foreign_owned_staging_root_is_rejected(storage, monkeypatch):
    monkeypatch.setattr(module.os, "getuid", lambda: storage[1].stat().st_uid + 1)
    with pytest.raises(ValueError, match="owner or mode"):
        module.validate_storage(*storage)


def test_unreadable_deploy_lock_is_not_treated_as_absent(tmp_path, monkeypatch):
    app, build = tmp_path / "app", tmp_path / "build"
    lstat = Path.lstat

    def denied(path):
        if path == build / module.LOCK:
            raise PermissionError(13, "denied", str(path))
        return lstat(path)

    app.mkdir()
    build.mkdir()
    monkeypatch.setattr(Path, "lstat", denied)
    monkeypatch.setattr(module, "_others_can_write", lambda path: False)
    with pytest.raises(PermissionError):
        module.validate_manager_guards(app, build)
