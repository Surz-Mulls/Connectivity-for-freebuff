package dev.continuity.app

import android.app.Application
import dev.continuity.app.core.Store
import dev.continuity.app.core.ShizukuClipboardBridge

class ContinuityApp : Application() {
    lateinit var store: Store
        private set
    lateinit var shizukuClipboard: ShizukuClipboardBridge
        private set

    override fun onCreate() {
        super.onCreate()
        store = Store(this)
        shizukuClipboard = ShizukuClipboardBridge()
        if (store.shizukuClipboardEnabled) shizukuClipboard.setEnabled(true)
    }
}
