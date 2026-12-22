import { PAGE_HEADINGS } from "@/components/admin-nav";
import { PageHeader } from "@/components/admin-shell";
import { SourceFeatureExplorer } from "@/components/source-feature-explorer";

export default function RecreationForestsPage() {
  return <><PageHeader {...PAGE_HEADINGS["/forests/recreation"]} /><SourceFeatureExplorer dataset="krforest_recreation_forests" noun="휴양림" /></>;
}
