# PixelPipe Encoder · Android alpha 01

[معماری فارسی، قرارداد پردازش و مسیر توسعه](ARCHITECTURE.fa.md) · [Android alpha downloads](https://github.com/mmahdighafoori10/PixelPipe-Encoder/releases/tag/android-v0.1.0-alpha01)

An independent, local-only Android app in the PixelPipe 0.4.0 visual family.
Minimum Android 10 (API 29). The installable test build is `io.pixelpipe.encoder.debug`
version `0.1.0-alpha01`. It is debug-signed, not a Play Store release.

## تست سریع روی گوشی

فقط فایل **PixelPipe-Android-0.1.0-alpha01-debug.apk** را برای استفادهٔ عادی نصب کنید.
بستهٔ جداگانه با پسوند androidTest مخصوص آزمون توسعه‌دهنده است و در بخش دانلود عمومی قرار ندارد. APK را فقط از منبع مورد اعتماد خود بگیرید.

۱. «افزودن ویدیو» را بزنید و دو فایل محلی، ترجیحاً MP4 با تصویر SDR و صدای AAC، انتخاب کنید.
۲. برای شروع، ۷۲۰ و نرخ فریم اصلی را انتخاب کنید. اگر فایل از قبل کوچک باشد، در حالت خودکار ممکن است برنامه به‌جای تولید نسخهٔ اضافه، «فایل اصلی حفظ شد» نشان دهد.
۳. با «بازگشت به صف» و انتخاب ۲۰ درصد، دوباره امتحان کنید. اگر خروجی هنوز بزرگ است یا به هدف نرسد، نسخهٔ جدید ذخیره نمی‌شود.
۴. برای بی‌صدا کردن بدون تبدیل تصویر، «حذف صدا» و سپس «فقط حذف صدا» را روشن کنید.
۵. نتیجه در Movies/PixelPipe ذخیره می‌شود. از خود برنامه می‌توانید نسخهٔ ذخیره‌شده را باز کنید یا به اشتراک بگذارید.

برای گزارش باگ، مدل گوشی، نسخهٔ اندروید، نوع فایل، تنظیمات، مرحلهٔ توقف و متن «جزئیات» کافی است. ارسال ویدیوی خصوصی لازم نیست.

## Build from this directory

Open this folder as its own Gradle project in Android Studio, or install JDK 17/21,
Android SDK Platform 36 and Build Tools 36.0.0. Set ANDROID_HOME and JAVA_HOME.
The wrapper pins Gradle 9.3.1 with a distribution checksum. AGP is pinned to 9.1.1.
Initial dependency resolution needs access to Gradle, Google Maven and Maven Central
unless the artifacts are already available. Runtime uses platform APIs only.

```powershell
.\gradlew.bat :app:assembleDebug :app:testDebugUnitTest :app:lintDebug :app:assembleDebugAndroidTest
```

On macOS/Linux use `sh gradlew` with the same tasks. The application APK is under
`app/build/outputs/apk/debug/`. The instrumentation APK is a separate artifact under
`app/build/outputs/apk/androidTest/debug/`. The GitHub alpha publishes the installable app
APK only, not the instrumentation APK or a signing key. Build production artifacts with
your own managed signing configuration.

The Gradle wrapper is included for development. See [Third-party notices](THIRD_PARTY_NOTICES.md).

## What was checked

- 15 local JVM tests: size limits, geometry, audio and retry budgets, missing metadata,
  queue snapshots, cancellation scope, stream validation, rotation and truncation.
- Android Lint: no issues in the final build. APK signatures and ZIP alignment verified.
- The separate device check was **compiled, not executed on a phone**. Hardware codecs,
  battery behavior, MediaStore access, sharing and the UI still need device validation.
- The two-second test-only synthetic AVC/AAC signal is in `app/src/androidTest/assets/`.
  It is not included in the main app. No user videos, user settings or signing keys are
  needed to rebuild.

## Optional developer check on an authorized test device

These commands install both **debug** packages on the selected test device. Replace SERIAL
with that device's identifier. Use a test device/profile with no important in-progress jobs.
Do not install the instrumentation APK for regular use.

```powershell
adb -s SERIAL install -r app/build/outputs/apk/debug/app-debug.apk
adb -s SERIAL install -r app/build/outputs/apk/androidTest/debug/app-debug-androidTest.apk
adb -s SERIAL shell am instrument -w io.pixelpipe.encoder.debug.test/io.pixelpipe.encoder.DeviceChecks
```

The expected result is `PixelPipe device checks PASS` and instrumentation result code
`-1`. The runner reads the synthetic fixture, checks the muted video packet hash, runs
AVC at 320×180 with a 25 fps cap and AAC passthrough, verifies 50 frames, and checks
pre-cancellation. It writes only temporary files in private cache. It does not exercise
the picker, foreground notification or real MediaStore publication.

## Manual acceptance gates before beta

| Scenario | Expected result |
|---|---|
| Android 10, 14 and 15/16; English, Persian, large text, narrow landscape | Inset-safe controls; Start, Stop, Skip and Details accessible; no permission required for full-library access |
| Portrait with rotation metadata, landscape 4K, 29.97/VFR input | Correct orientation and timestamps, no upscale; unsupported dimensions rejected clearly |
| Already compact or size unknown | No larger copy; no unknown-size publication |
| Explicit 20/40/60 target | Complete MP4 at or below the selected limit or no publication |
| AAC, no sound, non-AAC, HDR | Copy supported audio; mute when chosen; reject incompatible encodes without silently losing tracks or color |
| Skip, cancel, rotation, backgrounding and permission denial | No next-item skip, no duplicate batch; notification permission not needed to use in-app progress |
| Revoke input access, fill storage, kill process during copy | No source writes; no partial public output; recover pending jobs and receipts on next launch |
| First, midpoint and last frame, A/V sync, duration, opening and sharing | Validate with a second player on at least two chipset families before release |
