import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { SectionCard } from "./section-card";

test("교통 섹션 카드의 기본 크기, 하위 제목과 동작 영역을 보존한다", () => {
  const html = renderToStaticMarkup(<SectionCard title="수집" ariaLabel="수집 현황" headingLevel={3}
    description="기준정보" actions={<button type="button">갱신</button>} footer="이전 기록">최근 실행</SectionCard>);
  for (const text of ['data-size="default"', 'aria-label="수집 현황"', 'role="heading"', 'aria-level="3"',
    "기준정보", "최근 실행", "갱신", "이전 기록"]) expect(html).toContain(text);
});
