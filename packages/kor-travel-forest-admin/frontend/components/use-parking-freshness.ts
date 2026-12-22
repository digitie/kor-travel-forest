import { useEffect, useEffectEvent, useState } from "react";

export function useParkingFreshness(at: string | null | undefined, refresh: () => void) {
  const [freshAt, setFreshAt] = useState<string>();
  useEffect(() => {
    const remaining = Date.parse(at ?? "") + 600_000 - Date.now();
    if (!(remaining > 0)) {
      setFreshAt(undefined);
      return;
    }
    setFreshAt(at ?? undefined);
    const timer = window.setTimeout(() => setFreshAt(undefined), remaining);
    return () => window.clearTimeout(timer);
  }, [at]);
  const onFocus = useEffectEvent(refresh);
  useEffect(() => {
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, []);
  return !!at && freshAt === at;
}
