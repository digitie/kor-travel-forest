import {
  AccessibilityIcon, BabyIcon, BinocularsIcon, BirdIcon, FlagTriangleRightIcon, FlowerIcon, FootprintsIcon, GemIcon, HeartPulseIcon, HouseIcon, ImageIcon, InfoIcon, LandPlotIcon, MountainIcon,
  SignpostIcon, SproutIcon, TentIcon, ToiletIcon, TreePineIcon, TreesIcon, type LucideIcon,
} from "lucide-react";

const ICONS: Record<string, LucideIcon> = {
  trail: MountainIcon, path: FootprintsIcon, forest: TreePineIcon, garden: FlowerIcon, welfare: HeartPulseIcon, information: InfoIcon,
  shelter: HouseIcon, campsite: TentIcon, geosite: GemIcon, restroom: ToiletIcon,
  access: AccessibilityIcon, peak: FlagTriangleRightIcon, flowers: SproutIcon, kids: BabyIcon, fine: TreesIcon, national: LandPlotIcon,
  scenery: ImageIcon, view: BinocularsIcon, eco: BirdIcon, sign: SignpostIcon,
};

export function KindIcon({ icon }: { icon: string }) {
  const Icon = ICONS[icon] ?? TreePineIcon;
  return <Icon aria-hidden="true" strokeWidth={2.2} />;
}
