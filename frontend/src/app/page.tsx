/* Hallmark · design-system: design.md · macrostructure: parking-radar workbench
 * tokens: frontend/src/app/tokens.css
 */
import { CurrentStatusView } from "@/components/pages/current-status-view";

export const dynamic = "force-dynamic";
export const revalidate = 0;
export const fetchCache = "force-no-store";

export default function Page() {
  return <CurrentStatusView />;
}
