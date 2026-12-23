import { FlowerIcon, GemIcon, HeartPulseIcon, HouseIcon, InfoIcon, MountainIcon, TentIcon, ToiletIcon, TreePineIcon, type LucideIcon } from "lucide-react";

const ICONS: Record<string, LucideIcon> = {
  trail: MountainIcon, forest: TreePineIcon, garden: FlowerIcon, welfare: HeartPulseIcon, information: InfoIcon,
  shelter: HouseIcon, campsite: TentIcon, geosite: GemIcon, restroom: ToiletIcon,
};

export function KindIcon({ icon }: { icon: string }) {
  const Icon = ICONS[icon] ?? TreePineIcon;
  return <Icon aria-hidden="true" strokeWidth={2.2} />;
}
