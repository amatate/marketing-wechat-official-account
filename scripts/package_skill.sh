#!/usr/bin/env bash
# 打包 skill 分发 zip（排除运行时产物与缓存）
set -eo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NAME="marketing-wechat-official-account"
VERSION="$(date +%Y%m%d)"
OUT_DIR="${ROOT}/dist"
ZIP="${OUT_DIR}/${NAME}-skill-${VERSION}.zip"

mkdir -p "$OUT_DIR"
rm -f "$OUT_DIR/${NAME}-skill-"*.zip

cd "$(dirname "$ROOT")"
zip -r "$ZIP" "$NAME" \
  -x "$NAME/.git/*" \
  -x "$NAME/.venv/*" \
  -x "$NAME/state/*" \
  -x "$NAME/output/*" \
  -x "$NAME/cache/*" \
  -x "$NAME/.pytest_cache/*" \
  -x "$NAME/__pycache__/*" \
  -x "$NAME/*/__pycache__/*" \
  -x "$NAME/*/*/__pycache__/*" \
  -x "$NAME/**/*.pyc" \
  -x "$NAME/dist/*" \
  -x "$NAME/.DS_Store"

echo "Created: $ZIP"
ls -lh "$ZIP"
