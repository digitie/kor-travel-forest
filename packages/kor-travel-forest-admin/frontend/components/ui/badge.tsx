"use client";
import type { ComponentProps } from "react";
import { Badge as CommonBadge } from "@kor-travel/ui/badge";

type CommonBadgeProps = ComponentProps<typeof CommonBadge>;
/** 앱이 쓰는 이름. `destructive`는 공용 `destructive-tint`(불투명)로 그린다. */
export type BadgeVariant = Exclude<NonNullable<CommonBadgeProps["variant"]>, "destructive-tint">;

/**
 * 공용 `badgeVariants`(common ui 1.6.x 상태 변형·`size`)를 그대로 쓴다. 앱 고유 recipe는 지웠다.
 * 단 하나의 대응: 공용 `destructive`는 반투명 배경(`bg-destructive/10`)이라 지도·이미지 위 배지에서 대비가 바뀐다.
 * design.md(M4/C2)가 alpha 팔레트를 금지하므로 앱의 `destructive`는 공용 불투명판 `destructive-tint`로 보낸다.
 * 기본 크기는 관리 표 밀도인 `md`(24px, 옛 앱 recipe와 같은 높이)다.
 */
export function Badge({
  variant = "default",
  size = "md",
  ...props
}: Omit<CommonBadgeProps, "variant" | "tone"> & { variant?: BadgeVariant }) {
  return (
    <CommonBadge
      variant={variant === "destructive" ? "destructive-tint" : variant}
      size={size}
      {...props}
    />
  );
}
