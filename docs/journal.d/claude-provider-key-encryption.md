## 2026-12-18 — 관리자 설정 provider 키를 공용 암호화로 저장(`claude/commonize-phase2`)

- #419가 꺼 둔 provider 키 DB 저장을 공용 `kortravelcommon.secrets.SecretCipher`(common #251 `c1c206b`, extra `secrets`, AC-16)로 켰다.
  key env는 `FOREST_CREDENTIAL_ENCRYPTION_KEY`(`credential_key_env_name("FOREST_")`), `Settings`가 `.env`로도 받으므로 `from_value`.
- `0071_provider_key_ciphertext`: `runtime_settings.value` → `ciphertext`, `hint` 열, CHECK `ciphertext LIKE 'gAAAAA%'`(평문 차단).
  0069~0070 동안 값 저장이 꺼져 있었으므로 평문 행은 없다고 보고 데이터 이관은 없다(남아 있으면 CHECK 검증이 upgrade를 멈춘다).
- key 없음: 쓰기 503 `SECRET_KEY_MISSING`(쓰기·감사 없음), `writable=false`, 지우기·상태 조회는 그대로. 틀린 key 목록은 `Settings`
  검증 실패(기동 중단). 저장값을 읽지 못하면 env로 넘어가지 않고 비우며 공용 `SecretStatus.unreadable`(common #254 `ba375e76`,
  `status.error` = `SECRET_KEY_MISSING`·`SECRET_DECRYPT_FAILED`)로 알린다. 화면은 공용 설정 구역의 "읽을 수 없음" 표시를 그대로 쓴다.
- key 교체: `python -m app.services.runtime_settings rotate`(AC-16 4단계 중 ③).
- 응답 handler가 공용 `ProblemException`의 `code`를 모두 싣는다(`secret_key_missing_problem()`). #419의 앱 `ProblemCode.SECRET_KEY_MISSING`은 지웠다.
- `0070_ops_console_store_parity` downgrade를 공용 `kortravelcommon.ops.store.store_patch_downgrade_sql`(common #254)로 바꿨다. 0067이 이미
  dev10 모양이라 정확한 역연산이고(dev10 열은 남긴다), 운영자 확정 행이 있으면 55000으로 거절한다. PostgreSQL 왕복 시험
  `test_ops_console_store_parity_migration.py`를 더했다(downgrade 모양·재upgrade 동일·운영자 확정 행 거절).
- 적대 리뷰(암호·키 렌즈) 반영: ① `0071` downgrade는 저장 행을 지운다 — 옛 코드가 `value`의 Fernet token을 provider 키로 읽어
  원천 API에 보내는 경로를 막는다(런북 `migration.md`에 주의 추가). ② 한 번도 DB 값을 읽지 못한 프로세스는 env 키로 대신하지 않는다
  — Dagster `refresh_sync`는 키를 비우고 `ProviderKeysUnavailable`로 op을 실패시키고(재시도), API는 기동 확인 실패 때 키를 비운 채
  30초 주기 확인을 기다리며(`fail_closed`), 설정 상태 조회는 아직 못 읽었으면 한 번 더 읽고 그래도 못 읽으면 503이다(상태가 "정상"으로
  보이지 않게). ③ 운영 문구(compose·`.env.prod.example`·설정 화면)를 실제 동작(저장된 키는 env로 대신하지 않고 비움)에 맞췄다.
  ④ `_State`의 평문 필드는 repr에서 뺐고, 형식이 틀린 `hint`(손으로 고친 값)는 500 대신 싣지 않는다.
- 재리뷰 반영: 읽을 수 없어 빈 키(아직 못 읽음·복호화 불가)는 표본(fixture) client로도 대신하지 않는다(`runtime_settings.withheld`·
  `sample_clients_allowed`) — 공공데이터 수집은 `WithheldPublicDataClient`로 실패, 비행편·공휴일은 client 없음, 고속도로·유가는 live
  provider(키 없음 실패). 키가 읽히면 기존 재생성 경로가 실 client로 바꾼다. Dagster 작업 정리 sensor는 provider를 부르지 않으므로
  키를 다시 읽지 않는 `_base_settings()`를 쓴다(새 code-server에서 실행 중 loop 안 `refresh_sync` 예외 방지). log 가림은 키를 못 읽어도
  DB 비밀번호·토큰·env 원래 키를 계속 가린다. 키 저장(PATCH) 직후 확인이 실패해도 커밋된 저장을 503으로 보이지 않는다.
- 키 이름·위치 정렬(#423을 소유자 결정으로 합침, 1번 방식): 컨테이너 안 이름은 그대로 두고 compose가 호스트 새 이름
  `KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY`(odroid 공용 `/opt/kor-travel-odroid/.env`)를 우선, 없으면 옛 이름으로 대체해 매핑한다
  (backend·dagster-code-server·live backend). `deploy-prod-remote.sh`가 공용 `.env`에서 그 한 줄만 `sudo -n`으로 읽어 셸 env로 준다
  (공용 `.env` 전체를 `--env-file`로 넘기지 않음). compose 계약 시험 `test_credential_key_compose.py`, 런북·`.env.prod.example`·계획 문서 갱신.
  odroid `bringup.sh`(저장소 밖)의 같은 변경과 값 이전은 배포 담당 몫이다.
