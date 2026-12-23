import { PAGE_HEADINGS } from "@/components/admin-nav";
import { PageHeader } from "@/components/admin-shell";
import { PlaceLists } from "@/components/place-lists";

export default function PlaceListsPage() {
  return <><PageHeader {...PAGE_HEADINGS["/forests/lists"]} /><PlaceLists /></>;
}
