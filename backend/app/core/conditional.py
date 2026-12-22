"""Forest가 발급하는 약한 ETag의 조건부 조회 비교."""

from kortravelcommon.web.conditional import etag_matches


def matches_export_etag(header: str | None, etag: str) -> bool:
    # Common은 W/를 제거한 뒤 *를 비교한다. 기존 계약에서 W/*는 와일드카드가 아니다.
    if header and "W/*" in header:
        header = ",".join(tag for tag in header.split(",") if tag.strip() != "W/*")
    return etag_matches(header, etag)
