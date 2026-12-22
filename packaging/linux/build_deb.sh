#!/usr/bin/env bash
# Build installers/modlens_<version>_<arch>.deb on Debian/Ubuntu.
#   sudo apt install -y python3-pip libxcb-cursor0 dpkg-dev
#   pip install -r requirements.txt pyinstaller
#   bash packaging/linux/build_deb.sh
set -euo pipefail
cd "$(dirname "$0")/../.."
VERSION=$(python3 -c "import modlens; print(modlens.__version__)")
ARCH=$(dpkg --print-architecture)
python3 tools/build.py

PKG=build/deb/modlens_${VERSION}_${ARCH}
rm -rf "$PKG"
mkdir -p "$PKG/DEBIAN" "$PKG/opt/modlens" "$PKG/usr/bin" "$PKG/usr/share/applications" \
         "$PKG/usr/share/icons/hicolor/256x256/apps" "$PKG/usr/share/doc/modlens"
cp -a dist/ModLens/. "$PKG/opt/modlens/"
ln -s /opt/modlens/ModLens "$PKG/usr/bin/modlens"
cp packaging/build/icon_256.png "$PKG/usr/share/icons/hicolor/256x256/apps/modlens.png"
cp LICENSE "$PKG/usr/share/doc/modlens/copyright"

cat > "$PKG/usr/share/applications/modlens.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=ModLens
GenericName=Modbus and BACnet tool
Comment=Poll, test and log Modbus RTU/TCP and BACnet IP/MS-TP devices
Exec=/opt/modlens/ModLens %f
Icon=modlens
Terminal=false
Categories=Development;Engineering;Network;
MimeType=application/x-modlens-poll;application/x-modlens-workspace;
DESK

SIZE=$(du -sk "$PKG/opt" | cut -f1)
cat > "$PKG/DEBIAN/control" <<CTRL
Package: modlens
Version: ${VERSION}
Section: electronics
Priority: optional
Architecture: ${ARCH}
Installed-Size: ${SIZE}
Depends: libxcb-cursor0, libxkbcommon-x11-0, libegl1, libgl1, libfontconfig1, libdbus-1-3
Maintainer: Energy Tracks <support@energytracks.example>
Homepage: https://github.com/
Description: Modbus and BACnet poll and test tool
 ModLens reads and writes Modbus RTU/ASCII/TCP/UDP devices and BACnet/IP and
 MS/TP devices, with logging, charts and a traffic monitor.
 Developed by Eng. Mohammad Aldeek for Energy Tracks.
CTRL

cat > "$PKG/DEBIAN/postinst" <<'POST'
#!/bin/sh
set -e
command -v update-desktop-database >/dev/null && update-desktop-database -q /usr/share/applications || true
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q /usr/share/icons/hicolor || true
echo "ModLens installed. For RS-485/serial ports add your user to 'dialout':  sudo usermod -aG dialout \$USER"
POST
chmod 755 "$PKG/DEBIAN/postinst"

mkdir -p installers
dpkg-deb --build --root-owner-group "$PKG" "installers/modlens_${VERSION}_${ARCH}.deb"
echo "Built installers/modlens_${VERSION}_${ARCH}.deb"
