# Keep JNI bridge class and native methods untouched by R8 shrinking/obfuscation
-keep class com.tgpowersuite.app.core.RustCoreBridge {
    *;
}
-keepclassmembers class com.tgpowersuite.app.core.RustCoreBridge {
    native <methods>;
}

# Keep WorkManager worker constructors invoked reflectively
-keep class * extends androidx.work.CoroutineWorker {
    public <init>(android.content.Context, androidx.work.WorkerParameters);
}

# Keep ForegroundService and Application entry points
-keep class com.tgpowersuite.app.TgPowerApp
-keep class com.tgpowersuite.app.service.StreamingForegroundService

# Tink / security-crypto references optional JSR-305 annotations at compile time only
-dontwarn javax.annotation.Nullable
-dontwarn javax.annotation.concurrent.GuardedBy
