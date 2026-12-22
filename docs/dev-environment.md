# 개발 환경

Windows에서 편집하고 WSL2(Linux)에서 실행한다. 시험의 합격 기준은 언제나 WSL2와 CI의 결과다.

| 작업 | 실행하는 곳 |
|---|---|
| 편집, `git` | Windows와 WSL2 모두 가능 |
| 백엔드와 화면의 시험, 빌드 | WSL2 |
| Docker | WSL2 |
| 배포 스크립트 | WSL2 |

Windows 폴더(`/mnt/f/...`)에서 바로 시험을 돌리면 파일 접근이 느리다. 자주 돌릴 때는 WSL2 안에 사본을 두고 실행한다. SQLite 파일은 Windows 폴더에 두지 않는다.

## 도구 버전

| 도구 | 정하는 곳 |
|---|---|
| Node | 저장소 루트의 `.nvmrc` |
| npm | `packages/kor-travel-forest-admin/frontend/package.json`의 `packageManager` |
| Python 패키지 | `backend/uv.lock` |

`.npmrc`의 `engine-strict=true`를 끄거나 `--force`, `--legacy-peer-deps`로 우회하지 않는다.

```bash
nvm use
npm install --global "$(node -p 'require("./packages/kor-travel-forest-admin/frontend/package.json").packageManager')"
make admin-install
make backend-install
```

검사 명령은 [시험 실행](runbooks/testing.md)에 있다.

## 자주 막히는 곳

**WSL이 Windows의 Node를 쓴다.** `command -v node`가 `/mnt/c/`로 시작하면 섞인 것이다. WSL에 설치한 Node를 활성화하고 다시 확인한다.

**바꾼 화면이 보이지 않는다.** Windows에 남은 옛 서버가 같은 포트를 쥐고 있을 수 있다. PowerShell에서 확인한다.

```powershell
netstat -ano | Select-String ":12405|:12402"
Get-Process -Id <PID>
```

`wslrelay`면 정상이고 `node`면 Windows에서 뜬 다른 서버다. 확인한 번호만 끝낸다. 이름으로 모두 끝내면 다른 프로젝트의 서버까지 꺼진다.
