# 현재 상태

2026-12-22 기준이다. 날짜별 과정은 [작업 기록](journal.md)과 [조각](journal.d/README.md)에 있다.

## 저장소

- `kor-travel-transport@bc721730`을 복사하고 이름을 forest로 바꿨다. 그 이전의 journal·보고서·배포 기록은 모두 원본 서비스의 이력이다.
- 공항 주차와 전기차 충전소 기능을 제거했다. 공항 기준정보·출도착, 고속도로, 휴게소, 철도, 버스, 여객선, 유가는 남아 있다.
- 공개 유가 웹의 앱 이름을 `forest-public`으로 바꿨다. 유가 데이터의 이름은 바꾸지 않았다.

## 운영

- 배포된 적이 없다. 보존할 운영 데이터도 없다.
- compose의 포트와 Dagster location 설정이 원본과 같다. 같은 호스트에 배포하기 전에 [배포 런북](runbooks/deployment.md)의 안내를 확인한다.
- kor-travel-common의 소비자 목록에 forest가 없다. 채택 검사는 `kor-travel-transport` 이름으로 실행한다.

## 시각 표시

- 저장과 API는 UTC, 화면은 KST다. 화면에는 `observed_at`을 쓰고 `collected_at`은 운영 확인에만 쓴다. [수집 기준](architecture/collection.md)
