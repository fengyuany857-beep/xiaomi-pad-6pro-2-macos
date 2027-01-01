#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ ! -d dist/Liuqin120HzProbe.app ]; then
  ./make-app.sh
fi
open dist/Liuqin120HzProbe.app
