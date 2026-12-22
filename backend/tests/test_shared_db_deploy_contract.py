"""배포가 공용 DB의 forest 데이터베이스에 묶이는지 고정한다."""

from pathlib import Path


_BACKEND_ROOT = Path(__file__).resolve().parents[1]
# 로컬 체크아웃은 `<repo>/backend/tests`, Docker 이미지는 `/app/tests`에 있다.
# 두 환경 모두에서 Dockerfile이 복사한 scripts/를 우선해 계약 테스트를 실행한다.
_ROOT = _BACKEND_ROOT if (_BACKEND_ROOT / "scripts" / "deploy-prod-remote.sh").is_file() else _BACKEND_ROOT.parent

def test_deploy_binds_the_shared_database_name() -> None:
    script = (_ROOT / "scripts" / "deploy-prod.sh").read_text(encoding="utf-8")
    remote_script = (_ROOT / "scripts" / "deploy-prod-remote.sh").read_text(encoding="utf-8")

    # 공용 DB 대상은 DSN 정규식이 고정한다.
    assert "CUTOVER_RECEIPT" not in remote_script
    assert "CUTOVER_RECEIPT" not in script
    assert "@127\\.0\\.0\\.1:11000/kor_travel_forest$" in remote_script
    assert "DEPLOY_STAGE_ONLY" in script
    assert '--exclude=".env.prod.legacy"' in script
    assert "Candidate ${CANDIDATE_SHA} staged on ${REMOTE_HOST}; no containers were changed." in script
    assert "git rev-parse" not in remote_script
    assert "staged release manifest does not match candidate" in remote_script
