import "@/lib/address";
// 라우터와 화면을 초기화하기 전에 주소에서 일회용 코드를 지운다.
import { captureCallback } from "./lib/map-auth";

captureCallback();
