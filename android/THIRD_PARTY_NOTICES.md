# Android third-party notices

The Android source includes the Gradle 9.3.1 wrapper scripts and JAR, distributed
under Apache-2.0. The upstream [Gradle license](licenses/gradle-LICENSE.txt) and
[distribution notice](licenses/gradle-NOTICE.txt) are included for reference.
The Gradle distribution itself, Android SDK, and Maven dependencies are not
bundled in the source archive.

The app uses Android platform APIs. JUnit 4.13.2 is a build-time dependency
for JVM tests only and is not included in the application APK. The MP4 under
`app/src/androidTest/assets/` is a synthetic test pattern and tone, generated
for this project; it is not included in the application APK.
