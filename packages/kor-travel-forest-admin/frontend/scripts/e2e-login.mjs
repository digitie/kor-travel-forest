// 시험용 로그인 설정을 만들어 `이름=값` 줄로 낸다. 원문 비밀번호는 E2E_FOREST_UI_PASSWORD에서 읽고 출력하지 않는다.
// 사용: node scripts/e2e-login.mjs >> "$GITHUB_ENV"   또는   export $(node scripts/e2e-login.mjs)
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { hashAdminPassword } from "@kor-travel/ui/admin-password";
import { initializePasswordStore } from "@kor-travel/ui/admin-password-rotation";

const password = process.env.E2E_FOREST_UI_PASSWORD;
if (!password) throw new Error("E2E_FOREST_UI_PASSWORD가 필요합니다.");
// 계정을 여럿 두는 저장소. 부를 때마다 새로 만든다.
const store = join(mkdtempSync(join(tmpdir(), "forest-accounts-")), "password.sqlite");
initializePasswordStore(store, process.env.FOREST_UI_USER?.trim() || "admin");
console.log(`FOREST_UI_PASSWORD=${await hashAdminPassword(password)}`);
console.log(`FOREST_UI_PASSWORD_DB=${store}`);
