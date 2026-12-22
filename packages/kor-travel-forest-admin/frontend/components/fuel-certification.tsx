import { BadgeCheck } from "lucide-react";
import { InfoButton } from "./info-button";
import { QUALITY_CERTIFICATION, fuelCertifications } from "@/lib/fuel-certification";
import type { Place } from "@/lib/journey";
import { cn } from "@/lib/utils";

type Certified = Pick<Place, "is_kpetro" | "is_electronic">;

/** 마커용 작은 아이콘 묶음. 접근 이름과 hover 제목은 마커 버튼이 갖는다. */
export function FuelCertificationMarks({ place, className }: { place: Certified; className?: string }) {
  const items = fuelCertifications(place);
  if (!items.length) return null;
  return <span className={cn("fuel-cert-marks", className)} aria-hidden="true">
    {items.map(({ label, Icon, tone }) => <span key={label} className="fuel-cert-mark" data-tone={tone}><Icon size={11} strokeWidth={2.5} /></span>)}
  </span>;
}

/** 상세 패널용 아이콘 + 글자 배지. 설명은 화면 읽기 프로그램에도 전달한다. */
export function FuelCertificationBadges({ place }: { place: Certified }) {
  const items = fuelCertifications(place);
  if (!items.length) return null;
  return <ul className="fuel-cert-badges" aria-label="주유소 인증">
    {items.map(({ label, description, Icon, tone }) => <li key={label} className="fuel-cert-badge" data-tone={tone} title={description}>
      <Icon size={14} aria-hidden="true" />{label}<span className="sr-only"> · {description}</span>
    </li>)}
  </ul>;
}

/** 상세의 주유소 이름 옆 품질인증 아이콘. 누르면 이름과 설명을 보인다. */
export function FuelQualityButton({ place }: { place: Certified }) {
  if (!place.is_kpetro) return null;
  const { label, description } = QUALITY_CERTIFICATION;
  return <InfoButton label={label} icon={<BadgeCheck className="fuel-quality-icon" aria-hidden="true" />}>{description}</InfoButton>;
}

/** 목록 행의 이름 옆 품질인증 아이콘. 행 전체가 버튼이라 아이콘은 따로 누르지 않는다. */
export function FuelQualityIcon({ place }: { place: Certified }) {
  if (!place.is_kpetro) return null;
  const { label } = QUALITY_CERTIFICATION;
  return <BadgeCheck className="fuel-quality-icon" role="img" aria-label={label}><title>{label}</title></BadgeCheck>;
}
