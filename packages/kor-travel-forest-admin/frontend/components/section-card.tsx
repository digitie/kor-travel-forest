import { AdminSectionCard, type AdminSectionCardProps } from "@kor-travel/ui/admin-section-card";

/** 교통 화면의 기본 카드 크기와 제목 단계를 유지한다. */
export type SectionCardProps = Omit<AdminSectionCardProps, "headingLevel"> & {
  headingLevel?: 2 | 3 | 4;
};

export function SectionCard({ size = "default", ...props }: SectionCardProps) {
  return <AdminSectionCard size={size} {...props} />;
}
