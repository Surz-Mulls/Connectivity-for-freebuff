package dev.continuity.app.core

import android.content.ClipData
import android.content.ClipDescription
import android.content.pm.PackageManager
import android.os.IBinder
import android.os.Process
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.withContext
import org.lsposed.hiddenapibypass.HiddenApiBypass
import rikka.shizuku.Shizuku
import rikka.shizuku.ShizukuBinderWrapper
import rikka.shizuku.SystemServiceHelper

data class ShizukuClipboardStatus(
    val enabled: Boolean = false,
    val binderAvailable: Boolean = false,
    val permissionGranted: Boolean = false,
    val uid: Int = -1,
    val ready: Boolean = false,
    val message: String = "Shizuku clipboard reads are disabled.",
)

/**
 * One-shot access to Android's clipboard system Binder through Shizuku's ADB-shell identity.
 * No helper process, clipboard watcher or polling loop is created. Call readPrimaryText() only
 * after an explicit user action.
 */
class ShizukuClipboardBridge {
    private val mutableState = MutableStateFlow(ShizukuClipboardStatus())
    val state: StateFlow<ShizukuClipboardStatus> = mutableState

    @Volatile
    private var enabled = false

    private val binderReceivedListener = Shizuku.OnBinderReceivedListener { refreshState() }
    private val binderDeadListener = Shizuku.OnBinderDeadListener {
        mutableState.value = ShizukuClipboardStatus(
            enabled = enabled,
            message = if (enabled) "Shizuku stopped. Start it and refresh access."
                else "Shizuku clipboard reads are disabled."
        )
    }
    private val permissionListener =
        Shizuku.OnRequestPermissionResultListener { requestCode, _ ->
            if (requestCode == REQUEST_CODE) refreshState()
        }

    init {
        Shizuku.addBinderReceivedListenerSticky(binderReceivedListener)
        Shizuku.addBinderDeadListener(binderDeadListener)
        Shizuku.addRequestPermissionResultListener(permissionListener)
        refreshState()
    }

    fun setEnabled(value: Boolean) {
        enabled = value
        refreshState()
    }

    /** Must be invoked by a visible UI control; no permission prompt is shown in the background. */
    fun requestAccess() {
        if (!enabled) {
            mutableState.value = mutableState.value.copy(
                message = "Enable Shizuku background text reads first."
            )
            return
        }
        if (!Shizuku.pingBinder()) {
            refreshState()
            return
        }
        try {
            if (Shizuku.isPreV11()) {
                mutableState.value = mutableState.value.copy(
                    binderAvailable = true,
                    message = "Shizuku v11 or newer is required."
                )
            } else if (Shizuku.checkSelfPermission() == PackageManager.PERMISSION_GRANTED) {
                refreshState()
            } else {
                Shizuku.requestPermission(REQUEST_CODE)
            }
        } catch (error: Throwable) {
            mutableState.value = mutableState.value.copy(
                ready = false,
                message = "Unable to request Shizuku access (${error.javaClass.simpleName})."
            )
        }
    }

    fun refreshState() {
        if (!enabled) {
            mutableState.value = ShizukuClipboardStatus()
            return
        }
        if (!runCatching { Shizuku.pingBinder() }.getOrDefault(false)) {
            mutableState.value = ShizukuClipboardStatus(
                enabled = true,
                message = "Shizuku is not running. Start it with Wireless debugging, then refresh."
            )
            return
        }
        if (runCatching { Shizuku.isPreV11() }.getOrDefault(true)) {
            mutableState.value = ShizukuClipboardStatus(
                enabled = true,
                binderAvailable = true,
                message = "Shizuku v11 or newer is required."
            )
            return
        }
        val granted = runCatching {
            Shizuku.checkSelfPermission() == PackageManager.PERMISSION_GRANTED
        }.getOrDefault(false)
        if (!granted) {
            mutableState.value = ShizukuClipboardStatus(
                enabled = true,
                binderAvailable = true,
                message = "Shizuku permission is not granted. Tap Request / refresh access."
            )
            return
        }
        val uid = runCatching { Shizuku.getUid() }.getOrDefault(-1)
        if (uid != SHELL_UID) {
            mutableState.value = ShizukuClipboardStatus(
                enabled = true,
                binderAvailable = true,
                permissionGranted = true,
                uid = uid,
                message = "Connected as UID $uid. This clipboard adapter supports ADB shell UID 2000 only."
            )
            return
        }
        mutableState.value = ShizukuClipboardStatus(
            enabled = true,
            binderAvailable = true,
            permissionGranted = true,
            uid = uid,
            ready = true,
            message = "Ready: ADB shell clipboard reads are available for explicit Push clipboard actions."
        )
    }

    suspend fun readPrimaryText(): ShizukuClipboardReadDecision = withContext(Dispatchers.IO) {
        if (!enabled) {
            return@withContext ShizukuClipboardReadDecision.Unavailable("feature_disabled")
        }
        try {
            if (!Shizuku.pingBinder()) {
                refreshState()
                return@withContext ShizukuClipboardReadDecision.Unavailable("shizuku_not_running")
            }
            if (Shizuku.checkSelfPermission() != PackageManager.PERMISSION_GRANTED) {
                refreshState()
                return@withContext ShizukuClipboardReadDecision.Unavailable("permission_denied")
            }
            if (Shizuku.getUid() != SHELL_UID) {
                refreshState()
                return@withContext ShizukuClipboardReadDecision.Unavailable("adb_shell_backend_required")
            }

            // Exempt only the hidden classes needed to obtain and call the IClipboard interface.
            val bypassed = HiddenApiBypass.addHiddenApiExemptions(
                "Landroid/os/ServiceManager;",
                "Landroid/content/IClipboard;",
                "Landroid/content/IClipboard\$Stub;"
            )
            if (!bypassed) {
                return@withContext ShizukuClipboardReadDecision.Unavailable("hidden_api_access_denied")
            }

            val clipboardBinder = SystemServiceHelper.getSystemService("clipboard")
                ?: return@withContext ShizukuClipboardReadDecision.Unavailable("clipboard_service_missing")
            val clipboardInterface = Class.forName("android.content.IClipboard")
            val clipboardStub = Class.forName("android.content.IClipboard\$Stub")
            val asInterface = HiddenApiBypass.getDeclaredMethod(
                clipboardStub, "asInterface", IBinder::class.java
            )
            val clipboard = asInterface.invoke(null, ShizukuBinderWrapper(clipboardBinder))
                ?: return@withContext ShizukuClipboardReadDecision.Unavailable("clipboard_interface_missing")
            val getter = HiddenApiBypass.getDeclaredMethods(clipboardInterface)
                .firstOrNull { it.name == "getPrimaryClip" }
                ?: return@withContext ShizukuClipboardReadDecision.Unavailable("clipboard_api_unsupported")
            val args = buildClipboardArguments(getter.parameterTypes)
                ?: return@withContext ShizukuClipboardReadDecision.Unavailable("clipboard_signature_unsupported")
            val clip = getter.invoke(clipboard, *args) as? ClipData
                ?: return@withContext ShizukuClipboardReadDecision.Empty
            if (clip.itemCount == 0) return@withContext ShizukuClipboardReadDecision.Empty

            // URI-backed items are intentionally ignored: this fallback is text-only.
            val item = clip.getItemAt(0)
            val text = item.text?.toString()
            val sensitive = clip.description?.extras
                ?.getBoolean(ClipDescription.EXTRA_IS_SENSITIVE, false) ?: false
            ShizukuClipboardPolicy.validate(text, sensitive)
        } catch (error: Throwable) {
            val cause = error.cause ?: error
            ShizukuClipboardReadDecision.Unavailable(cause.javaClass.simpleName)
        }
    }

    private fun buildClipboardArguments(types: Array<Class<*>>): Array<Any?>? {
        if (types.isEmpty() || types.size > 4) return null
        var stringIndex = 0
        var intIndex = 0
        val userId = Process.myUid() / USER_ID_RANGE
        val args = arrayOfNulls<Any>(types.size)
        for (index in types.indices) {
            when (types[index]) {
                String::class.java -> args[index] = if (stringIndex++ == 0) SHELL_PACKAGE else null
                Integer.TYPE -> args[index] = if (intIndex++ == 0) userId else 0
                else -> return null
            }
        }
        if (stringIndex == 0 || intIndex == 0) return null
        return args
    }

    companion object {
        private const val REQUEST_CODE = 0x434C
        private const val SHELL_UID = 2000
        private const val USER_ID_RANGE = 100000
        private const val SHELL_PACKAGE = "com.android.shell"
    }
}
