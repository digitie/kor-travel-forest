"use client";

import "@kor-travel/tokens/font.css";
import "./globals.css";
import ErrorPage from "./error";

export default function GlobalError(props: { error: Error & { digest?: string }; reset: () => void }) {
  return <html lang="ko"><body><ErrorPage {...props} /></body></html>;
}
