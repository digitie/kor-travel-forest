import { createPasswordRotation } from "@kor-travel/ui/admin-password-rotation";
import { adminUsername, configuredPassword } from "./session";

// 공용 교체 모듈의 상한이 더 크므로 기존 로그인 상한을 초기 해시에도 적용한다.
function bootstrapHash(value: string | undefined) {
  const iterations = Number(value?.split("$")[1]);
  return iterations <= 2_000_000 ? value : undefined;
}

export function adminPasswordRotation() {
  const value = configuredPassword();
  return createPasswordRotation({
    path: process.env.FOREST_UI_PASSWORD_DB,
    actor: adminUsername(),
    bootstrapHash: value.startsWith("pbkdf2_sha256$") ? bootstrapHash(value) : undefined,
  });
}
