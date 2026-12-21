#!/bin/bash
set -euo pipefail
app="flutter/build/macos/Build/Products/Release/$APP_NAME.app"
exe=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleExecutable' "$app/Contents/Info.plist")
for binary in "$app/Contents/MacOS/$exe" "$app/Contents/MacOS/service"; do
    test -x "$binary"
    lipo "$binary" -verify_arch x86_64
done
codesign --force --sign - "$app/Contents/MacOS/service"
codesign --force --deep --sign - "$app"
codesign --verify --deep --strict --verbose=2 "$app"
stage="$PRIVATE_DIR/stage"
mkdir "$stage"
ditto "$app" "$stage/$APP_NAME.app"
ln -s /Applications "$stage/Applications"
image="$PRIVATE_DIR/client.dmg"
hdiutil create -volname "$APP_NAME" -srcfolder "$stage" -fs HFS+ -format UDZO "$image"
hdiutil verify "$image"
