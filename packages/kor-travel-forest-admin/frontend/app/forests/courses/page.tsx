import { PAGE_HEADINGS } from "@/components/admin-nav";
import { PageHeader } from "@/components/admin-shell";
import { SourceFeatureExplorer } from "@/components/source-feature-explorer";

export default function MountainCoursesPage() {
  return <><PageHeader {...PAGE_HEADINGS["/forests/courses"]} /><SourceFeatureExplorer dataset="krmount_courses" /></>;
}
