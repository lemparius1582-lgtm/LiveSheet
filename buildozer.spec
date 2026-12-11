[app]

title = LiveSheet
package.name = livesheet
package.domain = org.livesheet

source.dir = .
source.include_exts = py,png,jpg,kv,atlas

version = 0.1
requirements = python3==3.10.14,hostpython3==3.10.14,kivy==2.3.1

orientation = portrait
fullscreen = 0

android.archs = arm64-v8a, armeabi-v7a, x86_64
android.api = 33
android.minapi = 21
android.ndk = 25b
android.accept_sdk_license = True

[buildozer]

log_level = 2
warn_on_root = 0
