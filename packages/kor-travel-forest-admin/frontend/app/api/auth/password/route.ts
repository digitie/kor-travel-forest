import { createAdminPasswordHandler } from "@kor-travel/ui/admin-auth";

import { adminAuth } from "@/lib/admin-auth";
import { hasAdminRole } from "@/lib/admin-roles";
import { adminPasswordRotation } from "@/lib/session";

export const runtime = "nodejs";

const handle = createAdminPasswordHandler({
  ...adminAuth, canChangePassword: () => hasAdminRole("admin"), rotation: adminPasswordRotation,
});

export { handle as GET, handle as POST };
