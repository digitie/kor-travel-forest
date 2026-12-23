import type { Course } from "@/lib/api";
import { profilePath, type Scale } from "@/lib/format";

/** 목록의 작은 높낮이 그래프. 같은 값을 글로도 적으므로 화면 읽기에는 내지 않는다. */
export function SmallProfile({ course, scale }: { course: Course; scale: Scale }) {
  const path = profilePath(course, 148, 44, scale);
  if (!path) return null;
  return <svg viewBox="0 0 148 44" width="100%" height="44" preserveAspectRatio="none" aria-hidden="true">
    <path d={path.area} fill="var(--profile-fill)" />
    <path d={path.line} fill="none" stroke="var(--profile-line)" strokeWidth="1.6" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
  </svg>;
}

export function BigProfile({ course }: { course: Course }) {
  const values = course.profile;
  if (!values?.length) return null;
  const low = Math.min(...values) - 20, high = Math.max(...values, course.highest_meters ?? 0);
  // 위쪽 18은 "최고" 글자 자리다.
  const path = profilePath(course, 360, 78, { low, high, length: course.length_meters });
  if (!path) return null;
  return <div className="big-profile"><span aria-hidden="true">최고 {(course.highest_meters ?? Math.max(...values)).toLocaleString()}m</span><svg viewBox="0 0 360 96" preserveAspectRatio="none" role="img"
    aria-label={`높낮이 그래프. 출발 ${values[0]}m, 가장 높은 곳 ${course.highest_meters ?? Math.max(...values)}m, 끝 ${values.at(-1)}m`}>
    <g transform="translate(0 18)">
      <path d={path.area} fill="var(--profile-fill)" />
      <path d={path.line} fill="none" stroke="var(--profile-line)" strokeWidth="2" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
    </g>
  </svg></div>;
}
