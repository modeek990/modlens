#!/usr/bin/env bash
# Build installers/ModLens-<version>-macOS-<arch>.dmg on a Mac.
#   pip3 install -r requirements.txt pyinstaller pillow
#   bash packaging/macos/build_dmg.sh
set -euo pipefail
cd "$(dirname "$0")/../.."
VERSION=$(python3 -c "import modlens; print(modlens.__version__)")
ARCH=$(uname -m)
python3 tools/build.py
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString ${VERSION}" dist/ModLens.app/Contents/Info.plist || true
/usr/libexec/PlistBuddy -c "Add :NSHumanReadableCopyright string 'Copyright 2026 Energy Tracks'" dist/ModLens.app/Contents/Info.plist || true
# ad-hoc signature so Apple Silicon will start it (not notarized)
codesign --force --deep --sign - dist/ModLens.app

STAGE=build/dmg
rm -rf "$STAGE"; mkdir -p "$STAGE" installers
cp -R dist/ModLens.app "$STAGE/"
ln -s /Applications "$STAGE/Applications"
hdiutil create -volname "ModLens ${VERSION}" -srcfolder "$STAGE" -ov -format UDZO \
  "installers/ModLens-${VERSION}-macOS-${ARCH}.dmg"
echo "Built installers/ModLens-${VERSION}-macOS-${ARCH}.dmg"
