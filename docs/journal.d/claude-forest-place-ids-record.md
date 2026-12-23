## 2026-12-23 — cryptography 51.0.1, Common Python 1.11.0

- cryptography를 50.0.2에서 51.0.1로, Common Python을 1.10.0에서 1.11.0(`450f50ce`)으로 올렸다. 다른 의존성은 그대로다. Dagster는 공용 호스트와 같은 1.13.24다. forest가
  쓰는 묶음(`dagster`, `ops`, `secrets`, `web`)은 이 버전을 받는다.
- cryptography 50.0.2로 암호화한 고정 값을 관리자 설정의 저장소에 넣고 앱이 기동하며 읽는 시험을 더했다. 표준 base64와 URL용 base64로 적은 키를 모두 본다.
- Common 1.11.0에서 바뀐 `db_backup.list_backups`의 오류와 엄격한 YAML 로더는 forest가 쓰지 않는다. 백업 목록은 앱의 `backup_restore.py`가 만든다.
- Map에서 숲·산을 지우기 전에 산림청 등산로의 Map 번호를 먼저 이어받는다. 공개 지도에 쓰는 자료 8종의 번호를 이어받아도 저장된 여행의 등산로 20곳은 이어지지 않는다.
- 로그인 제한 설정은 앞단 설정을 확인한 뒤 따로 정한다. 공개 지도를 배포하며 함께 바꾸지 않는다. 설명을 [배포 런북](runbooks/deployment.md#로그인-제한을-주소별로-바꾸기) 한 곳에 모았다.
