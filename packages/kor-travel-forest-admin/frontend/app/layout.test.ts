import { readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, it } from "vitest";

// Chromium은 뒤로 가기 처리기를 등록한 순서대로 부른다. 라우터보다 늦게 연결되면 로그 상세가 닫히지 않고 화면이 넘어간다.
it("BackDismissRoot는 최상위 layout의 body 바로 아래 첫 요소다", () => {
  const source = readFileSync(join(process.cwd(), "app/layout.tsx"), "utf8").replace(/\{\/\*[\s\S]*?\*\/\}/g, "");
  expect(source).toMatch(/<body>\s*<BackDismissRoot \/>/);
});
