import { createAdminLoginHandler, verifyConfiguredPassword } from "@kor-travel/ui/admin-auth";
import { createAdminLoginLimit } from "@kor-travel/ui/admin-login-limit";

import { adminAuth } from "@/lib/admin-auth";
import { sanitizeLocalPath } from "@/lib/navigation";
import { adminPasswordRotation, configuredPassword, PASSWORD_MAX_ITERATIONS, SESSION_AUDIENCE } from "@/lib/session";

export const runtime = "nodejs";

export const POST = createAdminLoginHandler({
  ...adminAuth,
  sanitizeNext: sanitizeLocalPath,
  limit: createAdminLoginLimit({ key: SESSION_AUDIENCE }),
  // 저장소를 켰으면 저장소가 답한다. 읽지 못하면 예외이고 로그인은 503이다.
  verifyPassword: (password) => process.env.FOREST_UI_PASSWORD_DB !== undefined
    ? adminPasswordRotation().verify(password)
    : verifyConfiguredPassword(password, configuredPassword(), PASSWORD_MAX_ITERATIONS),
});
