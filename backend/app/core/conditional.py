"""압축 응답을 고르는 요청 헤더 판정."""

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
