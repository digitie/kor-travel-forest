// `@kor-travel/ui`의 build 스크립트(.mjs)는 타입 선언 없이 배포된다. 시험이 쓰는 내보내기만 선언한다.
declare module "@kor-travel/ui/copy-maplibre-worker.mjs" {
  export const WORKER_FILES: readonly string[];
  export function maplibreDist(cwd: string): string;
  export function copyMaplibreWorker(options?: { cwd?: string; dest?: string }): string;
}
