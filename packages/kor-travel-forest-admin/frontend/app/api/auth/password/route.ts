import { createAdminPasswordHandler } from "@kor-travel/ui/admin-auth";

import { adminAuth } from "@/lib/admin-auth";
import { adminAccounts } from "@/lib/session";

export const runtime = "nodejs";

const handle = createAdminPasswordHandler({
  ...adminAuth,
  canChangePassword: (username) => adminAccounts().password.canChangePassword(username),
  rotation: (username) => adminAccounts().password.rotation(username),
});

export { handle as GET, handle as POST };
