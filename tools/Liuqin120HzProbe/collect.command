#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ ! -x .build/release/Liuqin120HzProbe ]; then
  ./build.sh
fi
exec ./.build/release/Liuqin120HzProbe --duration 30 --interval 100
