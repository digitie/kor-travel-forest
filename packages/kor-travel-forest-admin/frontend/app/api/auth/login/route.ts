import { createAdminLoginHandler } from "@kor-travel/ui/admin-auth";

import { adminAuth, loginLimit } from "@/lib/admin-auth";
import { sanitizeLocalPath } from "@/lib/navigation";
import { adminAccounts } from "@/lib/session";

export const runtime = "nodejs";

export const POST = createAdminLoginHandler({
  ...adminAuth,
  multipleAccounts: true,
  sanitizeNext: sanitizeLocalPath,
  limit: loginLimit,
  verifyPassword: (password, username) => adminAccounts().login.verifyPassword(password, username),
  onLogin: (username) => adminAccounts().login.onLogin(username),
});
