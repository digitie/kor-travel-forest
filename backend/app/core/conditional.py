"""조건부·압축 응답을 고르는 요청 헤더 판정."""

from kortravelcommon.web.conditional import etag_matches


def matches_export_etag(header: str | None, etag: str) -> bool:
    # Common은 W/를 제거한 뒤 *를 비교한다. 기존 계약에서 W/*는 와일드카드가 아니다.
    if header and "W/*" in header:
        header = ",".join(tag for tag in header.split(",") if tag.strip() != "W/*")
    return etag_matches(header, etag)


def accepts_gzip(header: str) -> bool:
    for value in header.split(","):
        parts = [part.strip().lower() for part in value.split(";")]
        if parts[0] != "gzip":
            continue
        for part in parts[1:]:
            if part.startswith("q="):
                try:
                    return float(part[2:]) > 0
                except ValueError:
                    return False
        return True
    return False
