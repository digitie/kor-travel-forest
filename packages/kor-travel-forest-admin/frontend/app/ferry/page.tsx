import { MobilityPanel } from "@/components/mobility-panel";
import { PAGE_HEADINGS } from "@/components/admin-nav";
import { PageHeader } from "@/components/admin-shell";
import { ForestReferenceList } from "@/components/forest-reference-list";
import { FerryReference } from "@/components/ferry-reference";

export default function FerryPage() { return <><PageHeader {...PAGE_HEADINGS["/ferry"]} /><ForestReferenceList kind="ferry_port"><FerryReference /></ForestReferenceList><MobilityPanel dataset="ferry" /><MobilityPanel dataset="forecast" /><MobilityPanel dataset="specs" /></>; }
