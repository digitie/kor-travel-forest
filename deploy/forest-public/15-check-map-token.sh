#!/bin/sh
# nginx 템플릿에 넣기 전에 따옴표·공백·변수·개행을 거절한다. 실패해도 원문은 출력하지 않는다.
set -eu
case "${FOREST_MAP_READ_CREDENTIAL:-}" in
  ""|*[!A-Za-z0-9_-]*) exit 1 ;;
esac
[ "${#FOREST_MAP_READ_CREDENTIAL}" -ge 32 ] && [ "${#FOREST_MAP_READ_CREDENTIAL}" -le 128 ] || exit 1
