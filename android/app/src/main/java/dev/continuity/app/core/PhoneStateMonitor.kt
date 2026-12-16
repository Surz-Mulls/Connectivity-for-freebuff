package dev.continuity.app.core

import android.os.Build
import android.telephony.PhoneStateListener
import android.telephony.TelephonyCallback
import android.telephony.TelephonyManager
import java.util.concurrent.Executor

/** Read-only call-state listener. Caller identity is deliberately ignored. */
internal object PhoneStateMonitor {
    fun register(
        manager: TelephonyManager,
        executor: Executor,
        onStateChanged: (Int) -> Unit,
    ): () -> Unit = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
        Api31.register(manager, executor, onStateChanged)
    } else {
        Legacy.register(manager, onStateChanged)
    }

    private object Api31 {
        fun register(
            manager: TelephonyManager,
            executor: Executor,
            onStateChanged: (Int) -> Unit,
        ): () -> Unit {
            val callback = object : TelephonyCallback(), TelephonyCallback.CallStateListener {
                override fun onCallStateChanged(state: Int) = onStateChanged(state)
            }
            manager.registerTelephonyCallback(executor, callback)
            return { manager.unregisterTelephonyCallback(callback) }
        }
    }

    @Suppress("DEPRECATION")
    private object Legacy {
        fun register(manager: TelephonyManager, onStateChanged: (Int) -> Unit): () -> Unit {
            val listener = object : PhoneStateListener() {
                override fun onCallStateChanged(state: Int, incomingNumber: String?) {
                    onStateChanged(state)
                }
            }
            manager.listen(listener, PhoneStateListener.LISTEN_CALL_STATE)
            return { manager.listen(listener, PhoneStateListener.LISTEN_NONE) }
        }
    }
}
