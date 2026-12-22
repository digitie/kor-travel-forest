import { PAGE_HEADINGS } from "@/components/admin-nav";
import { PageHeader } from "@/components/admin-shell";
import { ForestMap } from "@/components/forest-map";

export default function MapPage() { return <><PageHeader {...PAGE_HEADINGS["/map"]} /><ForestMap mode="forest" /></>; }
