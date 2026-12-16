package dev.continuity.app.core

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.pm.PackageManager
import android.content.ClipData
import android.content.ClipDescription
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.media.RingtoneManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.Uri
import android.os.BatteryManager
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.provider.ContactsContract
import android.provider.OpenableColumns
import android.telephony.TelephonyManager
import androidx.core.content.ContextCompat
import android.util.Base64
import androidx.core.content.FileProvider
import dev.continuity.app.MainActivity
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.net.ServerSocket
import java.net.Socket
import java.security.KeyStore
import java.security.MessageDigest
import java.security.SecureRandom
import java.security.cert.X509Certificate
import java.util.Collections
import java.time.Instant
import java.util.concurrent.atomic.AtomicBoolean
import javax.net.ssl.KeyManagerFactory
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLServerSocket
import javax.net.ssl.SSLSocket
import javax.net.ssl.X509TrustManager

/**
 * Foreground service holding the identity, the TLS listener and all open sessions.
 *
 * The service is the only place that owns connection state; the UI reads [AppState].
 * Android 15 restrictions honoured here: the foreground service type is `connectedDevice`
 * (never `dataSync`), notifications are only posted once the user has granted
 * POST_NOTIFICATIONS, and no clipboard read happens in the background.
 */
class ContinuityService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private lateinit var store: Store
    private lateinit var notes: NotesStore
    private lateinit var identity: Identity
    private var serverSocket: SSLServerSocket? = null
    private val sessions = Collections.synchronizedList(mutableListOf<ContinuitySession>())
    @Volatile private var cameraRequest: CameraCaptureRequest? = null
    @Volatile private var lastSentTransferId = ""
    @Volatile private var lastSentSha = ""
    @Volatile private var lastSentOk = false
    private val running = AtomicBoolean(false)
    private var acceptJob: Job? = null
    private var statusJob: Job? = null
    private var stopCallStateMonitor: (() -> Unit)? = null
    private var callStateManager: TelephonyManager? = null
    @Volatile private var lastCallState = -1
    // Automatic reconnect to the last paired desktop (bounded exponential backoff, § policy):
    private val reconnectPolicy = ReconnectPolicy()
    private var reconnectAttempts = 0
    private var reconnectJob: Job? = null
    private var pairingDeferred: CompletableDeferred<Boolean>? = null
    private val connecting = AtomicBoolean(false)
    /** Set by the UI's Cancel button; checked between chunks so a transfer stops promptly. */
    @Volatile private var cancelTransfers = false
    /** Last digest this phone sent or applied; suppresses a clipboard echo loop. */
    @Volatile private var lastClipboardDigest = ""
    /** Whether the connected desktop currently holds a media snapshot from this phone. */
    @Volatile private var mediaPublished = false
    private val dndHandler = Handler(Looper.getMainLooper())
    private var dndRestore: Runnable? = null
    private val receiveDir by lazy { File(getExternalFilesDir(null), "received").apply { mkdirs() } }
    private val clipboardImageDir by lazy { File(cacheDir, "clipboard-images").apply { mkdirs() } }
    @Volatile private var clipboardImageFile: File? = null
    private val chunkBuffers = java.util.concurrent.ConcurrentHashMap<String, File>()

    override fun onCreate() {
        super.onCreate()
        store = (application as dev.continuity.app.ContinuityApp).store
        notes = NotesStore(this)
        identity = Identity.loadOrCreate(this, store.deviceName)
        createChannel()
        startForeground(NOTIFICATION_ID, buildNotification("Starting…"))
        registerReceiver(fileDecisionReceiver,
            android.content.IntentFilter().apply {
                addAction(ACTION_FILE_ACCEPT)
                addAction(ACTION_FILE_REJECT)
            }, Context.RECEIVER_NOT_EXPORTED)
        cleanupOrphanStaging()
    }

    /**
     * Resume is in-session only: a restart cannot resume a transfer, so staging files left by a
     * previous process are removed here. Documented limitation, not durable resume.
     */
    private fun cleanupOrphanStaging() {
        val orphanCount = receiveDir.listFiles { file ->
            file.name.startsWith(".") && file.name.endsWith(".part")
        }?.size ?: 0
        if (orphanCount > 0) {
            receiveDir.listFiles { file ->
                file.name.startsWith(".") && file.name.endsWith(".part")
            }?.forEach { runCatching { it.delete() } }
            note("removed $orphanCount orphaned staging file(s)")
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_CONNECT -> {
                val host = intent.getStringExtra("host") ?: ""
                val port = intent.getIntExtra("port", 0)
                val fingerprint = intent.getStringExtra("fingerprint")
                if (host.isNotEmpty() && port > 0) {
                    // Use an explicit pin for this attempt only. A blank field must not erase a
                    // good pin, and nothing is remembered until the session authenticates.
                    reconnectAttempts = 0    // an explicit user action resets the backoff series
                    cancelReconnect()
                    connect(host, port, fingerprint?.takeIf { it.isNotBlank() })
                }
            }
            ACTION_PUSH_CLIPBOARD -> pushClipboard()
            ACTION_RING_DESKTOP -> ringDesktop()
            ACTION_SEND_FILE -> {
                cancelTransfers = false
                intent.getStringExtra("uri")?.let { sendFile(Uri.parse(it)) }
            }
            ACTION_SEND_FILES -> {
                cancelTransfers = false
                intent.getStringArrayListExtra("uris")
                    ?.mapNotNull { runCatching { Uri.parse(it) }.getOrNull() }
                    ?.let { sendFiles(it) }
            }
            ACTION_CANCEL_TRANSFERS -> cancelTransfers = true
            ACTION_SYNC_NOW -> syncNow()
            ACTION_REFRESH_CALL_STATE -> refreshCallStateMonitor()
            ACTION_STOP -> {
                stopSelf()
                return START_NOT_STICKY
            }
        }
        refreshCallStateMonitor()
        startListening()
        if (intent?.action == null && store.lastDesktopTarget != null &&
            store.expectedFingerprint() != null
        ) {
            // Process death, START_STICKY restart or the boot receiver: resume the trusted
            // target with the normal bounded retry policy. No new trust is created here.
            scheduleReconnect("service restarted")
        }
        return START_STICKY
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onDestroy() {
        running.set(false)
        cancelReconnect()
        MediaRelay.detach()
        runCatching { unregisterReceiver(fileDecisionReceiver) }
        fileDecision.values.forEach { it.deferred.complete(false) }
        fileDecision.clear()
        acceptJob?.cancel()
        statusJob?.cancel()
        statusJob = null
        stopCallStateMonitor?.invoke()
        stopCallStateMonitor = null
        callStateManager = null
        dndRestore?.let(dndHandler::removeCallbacks)
        dndRestore = null
        runCatching { serverSocket?.close() }
        sessions.forEach { it.stop() }
        sessions.clear()
        scope.cancel()
        super.onDestroy()
    }

    // ------------------------------------------------------------------ server
    private fun startListening() {
        if (!running.compareAndSet(false, true)) return
        acceptJob = scope.launch {
            val context = serverContext()
            val socket = try {
                (context.serverSocketFactory.createServerSocket(0) as SSLServerSocket).apply {
                    reuseAddress = true
                    needClientAuth = false
                }
            } catch (exc: Exception) {
                note("could not open listener: ${exc.message}")
                running.set(false)
                return@launch
            }
            serverSocket = socket
            note("listening on port ${socket.localPort}")
            updateNotification("Waiting for your computer · port ${socket.localPort}")
            AppState.status.value = statusJson(port = socket.localPort)
            while (running.get()) {
                val accepted: Socket? = try {
                    socket.accept()
                } catch (exc: Exception) {
                    null
                }
                if (accepted == null) break
                attach(accepted, initiator = false)
            }
        }
    }

    private fun serverContext(): SSLContext {
        val keyStore = KeyStore.getInstance("PKCS12").apply { load(null, null) }
        keyStore.setKeyEntry("device", identity.privateKey(), PASSWORD, arrayOf(identity.certificate))
        val kmf = KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm())
        kmf.init(keyStore, PASSWORD)
        return SSLContext.getInstance("TLSv1.3").apply {
            init(kmf.keyManagers, null, SecureRandom())
        }
    }

    private fun clientContext(): SSLContext {
        // TLS is confidentiality only; the desktop is authenticated by pinned fingerprint + signature.
        val manager = object : X509TrustManager {
            override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) {}
            override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) {}
            override fun getAcceptedIssuers(): Array<X509Certificate> = arrayOf()
        }
        return SSLContext.getInstance("TLSv1.3").apply {
            init(null, arrayOf(manager), SecureRandom())
        }
    }

    private fun connect(host: String, port: Int, pinnedFingerprint: String? = null) {
        val target = DesktopTarget.fromParts(host, port) ?: run {
            note("invalid desktop address")
            return
        }
        // One connect attempt at a time: a reconnect timer and an explicit tap must not race
        // into two handshakes for the same target.
        if (!connecting.compareAndSet(false, true)) {
            note("a connection attempt is already in progress")
            return
        }
        scope.launch {
            try {
                val socket = try {
                    (clientContext().socketFactory.createSocket(target.host, target.port) as SSLSocket).apply {
                        soTimeout = 30_000
                    }
                } catch (exc: Exception) {
                    note("connect failed: ${exc.message}")
                    scheduleReconnect("connect failed: ${exc.message}")
                    return@launch
                }
                val pin = pinnedFingerprint
                    ?: store.trustedFingerprintFor(target.host, target.port)
                    ?: if (target.host == store.lastDesktopHost &&
                        target.port == store.lastDesktopPort
                    ) {
                        store.expectedFingerprintValue
                    } else {
                        // A different, never-pinned endpoint is a new pairing: SAS confirmation
                        // is required, so an old desktop pin must not block it.
                        null
                    }
                attach(socket, initiator = true, target = target, pinned = pin)
            } finally {
                connecting.set(false)
            }
        }
    }

    // -------------------------------------------------- automatic reconnect (§ policy)
    private fun cancelReconnect() {
        reconnectJob?.cancel()
        reconnectJob = null
    }

    /** A trusted session that ended on its own comes back with bounded backoff and jitter. */
    private fun scheduleReconnect(reason: String) {
        if (!running.get()) return
        val host = store.lastDesktopHost ?: return
        val port = store.lastDesktopPort ?: return
        // Pinned identity required; a revoked peer is never silently re-paired or re-trusted.
        val fingerprint = store.expectedFingerprintValue ?: return
        if (store.isRevoked(fingerprint)) return
        // Reserve the attempt before scheduling. The old code incremented only in attach()'s
        // onClosed, so a TCP connect failure retried forever without ever exhausting the budget.
        val attempt = reconnectPolicy.reserveAttempt(reconnectAttempts) ?: run {
            note("reconnect gave up after $reconnectAttempts attempts — $reason")
            return
        }
        reconnectAttempts = attempt
        cancelReconnect()
        val delay = reconnectPolicy.withinJitter(reconnectPolicy.delayFor(attempt))
        reconnectJob = scope.launch {
            kotlinx.coroutines.delay(delay)
            if (!running.get() || store.isRevoked(fingerprint)) return@launch
            note("reconnecting to $host:$port (attempt $attempt/$reconnectPolicy.maxAttempts)")
            connect(host, port)
        }
    }

    private fun attach(socket: Socket, initiator: Boolean,
                       target: DesktopTarget? = null, pinned: String? = null) {
        val session = ContinuitySession(
            identity = identity,
            store = store,
            socket = socket,
            initiator = initiator,
            handler = ::handleMessage,
            blobHandler = ::handleBlob,
            approver = ::approvePairing,
            pinnedFingerprint = pinned,
            onReady = { ready ->
                val peer = ready.peer
                if (peer != null && peer.trusted) {
                    // Persist the authenticated fingerprint and endpoint only now, after the
                    // handshake and any SAS confirmation. A failed or unpaired attempt leaves
                    // the previous trusted target untouched.
                    store.expectedFingerprintValue = peer.fingerprint
                    if (target != null) {
                        store.rememberDesktop(target.host, target.port)
                        store.rememberTrustedEndpoint(peer.fingerprint, target.host, target.port)
                    }
                }
                onSessionReady(ready)
            },
            onClosed = { closed, failure ->
                sessions.remove(closed)
                AppState.status.value = statusJson(port = serverSocket?.localPort ?: 0)
                note(failure?.let { "session closed: $it" } ?: "session closed")
                if (initiator) {
                    // scheduleReconnect reserves the attempt; incrementing here as well would
                    // consume two attempts for one closed session.
                    scheduleReconnect(failure ?: "session closed")
                }
            }
        )
        sessions.add(session)
        session.start()
    }

    private fun onSessionReady(session: ContinuitySession) {
        val peer = session.peer ?: return
        if (peer.trusted) {
            reconnectAttempts = 0      // success resets the backoff series
            cancelReconnect()
        }
        note("connected to ${peer.name} (${if (peer.trusted) "pinned" else "unpaired"})")
        val desktop = JSONObject()
            .put("name", peer.name)
            .put("fingerprint", peer.fingerprint)
            .put("trusted", peer.trusted)
        AppState.status.value = statusJson(port = serverSocket?.localPort ?: 0).put("desktop", desktop)
        updateNotification("Connected to ${peer.name}")
        if (peer.trusted) {
            session.send(Protocol.Msg.STATUS, batteryStatus())
            startStatusTelemetry()
            // Read the real active MediaSession now that a trusted desktop is present. attach()
            // is idempotent and catches the missing-notification-access SecurityException.
            MediaRelay.attach(this)
            MediaRelay.refresh()
            if (store.callStateCapabilityAdvertised()) {
                val manager = callStateManager
                    ?: getSystemService(Context.TELEPHONY_SERVICE) as TelephonyManager
                sendCallState(session, manager.callState)
            }
        }
    }

    /**
     * Keep the desktop's battery/network indicators current without polling aggressively or
     * holding a wake lock. The immediate snapshot is sent by onSessionReady(); this loop refreshes
     * every five minutes only while at least one trusted connection remains active.
     */
    private fun refreshCallStateMonitor() {
        if (!store.callStateCapabilityAdvertised()) {
            stopCallStateMonitor?.invoke()
            stopCallStateMonitor = null
            callStateManager = null
            lastCallState = -1
            return
        }
        if (stopCallStateMonitor != null) return
        try {
            val manager = getSystemService(Context.TELEPHONY_SERVICE) as TelephonyManager
            callStateManager = manager
            stopCallStateMonitor = PhoneStateMonitor.register(
                manager, ContextCompat.getMainExecutor(this)
            ) { state ->
                sendCallStateToTrustedPeers(state)
            }
            sendCallStateToTrustedPeers(manager.callState)
            note("mobile call-state relay enabled (state only; no caller ID or call log)")
        } catch (exc: SecurityException) {
            store.refreshCallStatePermission()
            stopCallStateMonitor?.invoke()
            stopCallStateMonitor = null
            callStateManager = null
            note("call-state relay unavailable: READ_PHONE_STATE is not granted")
        } catch (exc: Exception) {
            stopCallStateMonitor?.invoke()
            stopCallStateMonitor = null
            callStateManager = null
            note("call-state relay unavailable: ${exc.message}")
        }
    }

    private fun sendCallStateToTrustedPeers(state: Int) {
        if (!store.callStateCapabilityAdvertised()) {
            refreshCallStateMonitor()
            return
        }
        if (state == lastCallState) return
        lastCallState = state
        val body = callStateBody(state)
        val peers = synchronized(sessions) {
            sessions.filter { it.peer?.trusted == true }.toList()
        }
        peers.forEach { peer ->
            runCatching { peer.send(Protocol.Msg.PHONE_CALL_STATE, body) }
        }
        AppState.note("mobile call state: ${body.optString("state")}")
    }

    private fun sendCallState(session: ContinuitySession, state: Int) {
        if (session.peer?.trusted != true || !store.callStateCapabilityAdvertised()) return
        runCatching { session.send(Protocol.Msg.PHONE_CALL_STATE, callStateBody(state)) }
    }

    private fun callStateBody(state: Int): JSONObject {
        val label = when (state) {
            TelephonyManager.CALL_STATE_RINGING -> "ringing"
            TelephonyManager.CALL_STATE_OFFHOOK -> "offhook"
            else -> "idle"
        }
        return JSONObject().put("state", label).put("observed_at", Instant.now().toString())
    }

    private fun startStatusTelemetry() {
        if (statusJob?.isActive == true) return
        statusJob = scope.launch {
            while (running.get()) {
                delay(STATUS_TELEMETRY_INTERVAL_MS)
                if (!running.get()) break
                val trusted = synchronized(sessions) {
                    sessions.filter { it.peer?.trusted == true }
                }
                if (trusted.isEmpty()) break
                val snapshot = batteryStatus()
                trusted.forEach { peer ->
                    // A single stale socket must not cancel telemetry for another trusted peer.
                    runCatching { peer.send(Protocol.Msg.STATUS, snapshot) }
                }
            }
        }
    }

    private suspend fun approvePairing(request: JSONObject): Boolean {
        val deferred = CompletableDeferred<Boolean>()
        pairingDeferred = deferred
        AppState.pairing.value = request
        val answer = withTimeoutOrNull(90_000) { deferred.await() } ?: false
        AppState.pairing.value = null
        pairingDeferred = null
        return answer
    }

    fun answerPairing(accepted: Boolean) {
        pairingDeferred?.complete(accepted)
    }

    // ------------------------------------------------------------------ dispatch
    private fun handleMessage(session: ContinuitySession, msg: JSONObject): JSONObject? {
        val type = msg.getString("type")
        val body = msg.optJSONObject("body") ?: JSONObject()
        return when (type) {
            Protocol.Msg.CLIPBOARD_SET -> {
                when (val decision = ClipboardPolicy.receive(
                    enabled = store.clipboardEnabled,
                    direction = store.clipboardDirection,
                    privacyMode = store.privacyMode,
                    allowSensitive = store.clipboardAllowSensitive,
                    body = body,
                )) {
                    is ClipboardDecision.Reject -> {
                        session.sendError(decision.code, decision.reason)
                        null
                    }
                    is ClipboardDecision.Accept -> {
                        val applied = setClipboard(decision.text, decision.sensitive)
                        if (applied) lastClipboardDigest = decision.digest
                        // Metadata only: never put clipboard content in logs or status.
                        AppState.note(
                            "clipboard from desktop: " +
                                (if (applied) "applied" else "write failed") +
                                " (${decision.text.length} chars)"
                        )
                        JSONObject().put("digest", decision.digest).put("applied", applied)
                    }
                }
            }
            Protocol.Msg.FILE_OFFER -> acceptOffer(session, body)
            Protocol.Msg.FILE_DONE -> finishTransfer(session, body)
            Protocol.Msg.HANDOFF_URL -> {
                val url = body.optString("url", "")
                if (!url.startsWith("http://") && !url.startsWith("https://")) {
                    session.sendError("protocol.unsupported", "only http(s) links are opened")
                    null
                } else {
                    openHandoffNotification(url, body.optString("title", ""))
                    JSONObject().put("accepted", true)
                }
            }
            Protocol.Msg.FIND_RING -> {
                ring(body.optInt("duration_s", 10))
                JSONObject().put("ok", true)
            }
            Protocol.Msg.STATUS_REQUEST -> batteryStatus()
            Protocol.Msg.NOTIFY_ACTION -> {
                // Reply/dismiss about a mirrored notification goes through the real listener.
                val key = body.optString("key")
                val actionId = body.optString("action_id")
                if (key.isEmpty()) {
                    JSONObject().put("ok", false).put("error", "notification key required")
                } else {
                    val done = if (actionId == "dismiss") NotificationRelay.dismiss(key)
                               else NotificationRelay.reply(
                    key, actionId, body.optString("reply_text", ""))
                    JSONObject().put("ok", done)
                }
            }
            Protocol.Msg.PHONE_DIAL -> {
                val number = CommsPolicy.normalizeNumber(body.optString("number"))
                when {
                    number == null -> {
                        session.sendError("protocol.json", "invalid phone number")
                        null
                    }
                    store.privacyMode -> {
                        session.sendError("privacy.blocked", "call/SMS handoff is disabled")
                        null
                    }
                    else -> {
                        // ACTION_DIAL only pre-fills the system dialer; this app never requests
                        // CALL_PHONE and never places a call itself.
                        val intent = Intent(Intent.ACTION_DIAL,
                            Uri.parse(CommsPolicy.telUri(number)))
                        val delivered = deliverComms(intent, "Open dialer",
                            "A paired computer asked to show a number in your dialer.")
                        AppState.note("dialer handoff delivered: $delivered")
                        JSONObject().put("ok", true).put("delivered", delivered)
                    }
                }
            }
            Protocol.Msg.PHONE_SMS -> {
                val number = CommsPolicy.normalizeNumber(body.optString("number"))
                val text = CommsPolicy.normalizeText(body.optString("text"))
                when {
                    number == null || text == null -> {
                        session.sendError("protocol.json", "invalid SMS number or text")
                        null
                    }
                    store.privacyMode -> {
                        session.sendError("privacy.blocked", "call/SMS handoff is disabled")
                        null
                    }
                    else -> {
                        // Compose only. The user and the messaging app decide whether to send;
                        // there is no SEND_SMS permission and no silent send path.
                        val intent = Intent(Intent.ACTION_SENDTO,
                            Uri.parse(CommsPolicy.smsUri(number)))
                            .putExtra("sms_body", text)
                        val delivered = deliverComms(intent, "Compose message",
                            "A paired computer prepared a message. Tap to open your messaging app.")
                        JSONObject().put("ok", true).put("delivered", delivered)
                    }
                }
            }
            Protocol.Msg.PHONE_CONTACTS -> {
                val query = body.optString("query", "").trim()
                when {
                    query.length > 64 -> {
                        session.sendError("protocol.json", "contact query is too long")
                        null
                    }
                    checkSelfPermission(Manifest.permission.READ_CONTACTS) !=
                        PackageManager.PERMISSION_GRANTED -> {
                        session.sendError("capability.denied",
                            "READ_CONTACTS is not granted on this phone")
                        null
                    }
                    else -> JSONObject().put("results", lookupContacts(query)).put("ok", true)
                }
            }
            Protocol.Msg.NOTES_SYNC -> {
                when {
                    store.privacyMode -> {
                        session.sendError("privacy.blocked", "notes sync is paused")
                        null
                    }
                    else -> {
                        val merged = runCatching { notes.merge(body) }.getOrElse {
                            session.sendError("protocol.json", "invalid notes payload")
                            return null
                        }
                        AppState.note("notes synced: ${merged.applied} update(s), " +
                            "${merged.conflicts} conflict(s)")
                        notes.syncPayload()
                    }
                }
            }
            Protocol.Msg.PHOTO_LIST -> {
                val limit = body.optInt("limit", 40)
                when {
                    !store.filesEnabled || store.privacyMode -> {
                        session.sendError("privacy.blocked", "photo sharing is disabled")
                        null
                    }
                    limit !in 1..PhotoShelf.MAX_ITEMS -> {
                        session.sendError("protocol.json", "invalid photo limit")
                        null
                    }
                    !PhotoShelf.permissionGranted(this) -> {
                        session.sendError("capability.denied",
                            "photo access is not granted; use the system picker")
                        null
                    }
                    else -> PhotoShelf.payload(this, limit)
                }
            }
            Protocol.Msg.DND_SET -> {
                val enabled = body.opt("enabled")
                val duration = body.optInt("duration_s", 0)
                when {
                    enabled !is Boolean -> {
                        session.sendError("protocol.json", "DND state must be a boolean")
                        null
                    }
                    duration !in 0..86_400 -> {
                        session.sendError("protocol.json", "invalid DND duration")
                        null
                    }
                    !store.dndRemoteEnabled -> {
                        session.sendError("capability.denied",
                            "remote DND is disabled in the phone settings")
                        null
                    }
                    !store.dndAccessGranted() -> {
                        session.sendError("capability.denied",
                            "notification policy access is not granted")
                        null
                    }
                    else -> applyDnd(enabled, duration)
                }
            }
            Protocol.Msg.MEDIA_COMMAND -> {
                when {
                    session.peer?.caps?.contains(Protocol.Caps.MEDIA_CONTROL) != true -> {
                        session.sendError("capability.denied",
                            "this desktop did not advertise media.control")
                        null
                    }
                    !store.mediaEnabled || store.privacyMode -> {
                        session.sendError("privacy.blocked", "media control is disabled")
                        null
                    }
                    else -> {
                        val command = body.optString("command")
                        val ok = MediaRelay.command(command)
                        JSONObject().put("ok", ok).put(
                            "error", if (ok) "" else "no active media session for this command")
                    }
                }
            }
            Protocol.Msg.CAMERA_REQUEST -> {
                val id = body.optString("request_id")
                val mode = body.optString("mode", "photo")
                when {
                    !UUID_PATTERN.matches(id) -> {
                        session.sendError("protocol.json", "invalid camera request id")
                        null
                    }
                    mode !in setOf("photo", "scan") -> {
                        session.sendError("protocol.unsupported", "unknown camera mode")
                        null
                    }
                    !store.filesEnabled || store.privacyMode -> {
                        session.sendError("privacy.blocked", "camera handoff is disabled")
                        null
                    }
                    else -> {
                        // Never opens the camera from this background handler: it raises a visible
                        // consent activity, and only the person holding the phone can capture.
                        val request = CameraCaptureRequest(id, mode)
                        cameraRequest = request
                        AppState.pendingCamera.value = request
                        startActivity(Intent(this, MainActivity::class.java).apply {
                            action = ACTION_CAMERA_REQUEST
                            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or
                                Intent.FLAG_ACTIVITY_REORDER_TO_FRONT)
                            putExtra("request_id", id)
                            putExtra("mode", mode)
                        })
                        JSONObject().put("ok", true).put("accepted", true)
                            .put("mode", mode)
                    }
                }
            }
            Protocol.Msg.DEX_PROBE -> JSONObject().put("supported", false)
                .put("reason", "DeX sessions are supervised on the desktop with adb/scrcpy")
            Protocol.Msg.PRIVACY_SET -> {
                session.sendError("privacy.blocked", "privacy is local-only")
                null
            }
            Protocol.Msg.TRUST_REVOKE -> {
                val fingerprint = body.optString("fingerprint")
                if (fingerprint.isNotEmpty()) {
                    store.revoke(fingerprint)
                    if (fingerprint == store.expectedFingerprintValue) cancelReconnect()
                    sessions.firstOrNull { it.peer?.fingerprint == fingerprint }?.stop()
                }
                JSONObject().put("revoked", true)
            }
            else -> {
                session.sendError("protocol.unsupported", "no handler for $type")
                null
            }
        }
    }

    private data class Incoming(
        val id: String,
        val name: String,
        val size: Long,
        val digest: String,
        val peer: String,
        val staging: File,
        val destination: File,
        var written: Long = 0L,
        var state: String = "receiving",   // receiving | finalising
        val purpose: String = "file",
        val mime: String = "application/octet-stream",
    )

    /** One consent dialog, bound to (peer fingerprint, transfer id) so it cannot be hijacked. */
    private data class OfferCard(
        val id: String,
        val peerFingerprint: String,
        val peerName: String,
        val name: String,
        val size: Long,
    ) {
        val key: String get() = "$peerFingerprint|$id"
        val notificationId: Int get() = key.hashCode()
    }

    private class PendingApproval(val offer: OfferCard) {
        val deferred = CompletableDeferred<Boolean>()
    }

    private val incoming = java.util.concurrent.ConcurrentHashMap<String, Incoming>()
    private val transferLock = Any()
    private val fileDecision =
        java.util.concurrent.ConcurrentHashMap<String, PendingApproval>()
    /** Atomic pre-approval reservation, transfer id -> reserving peer fingerprint. */
    private val pendingOffers = java.util.concurrent.ConcurrentHashMap<String, String>()
    private val rejectedIds = java.util.concurrent.ConcurrentHashMap<String, Long>()

    /** Accept/Reject buttons on the incoming-file notification. Not exported: same-app broadcasts. */
    private val fileDecisionReceiver = object : android.content.BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) {
            val id = intent?.getStringExtra("transfer_id") ?: return
            val fingerprint = intent.getStringExtra("fingerprint") ?: return
            val approval = fileDecision["$fingerprint|$id"] ?: return
            // The pending approval is bound to peer, name and size; a stale or foreign broadcast
            // must never resolve somebody else's dialog.
            if (approval.offer.peerFingerprint != fingerprint) return
            approval.deferred.complete(intent.action == ACTION_FILE_ACCEPT)
        }
    }

    private fun handleBlob(session: ContinuitySession, header: JSONObject, data: ByteArray) {
        if (header.optString("type") != Protocol.Msg.FILE_CHUNK) return
        val id = header.optString("transfer_id")
        val transfer = incoming[id]
        if (transfer == null) {
            session.sendError("protocol.unsafe", "chunk for an unknown transfer")
            return
        }
        if (session.peer?.fingerprint != transfer.peer) {
            session.sendError("identity.mismatch", "transfer belongs to another device")
            return
        }
        synchronized(transferLock) {
            if (transfer.state != "receiving") {
                // finalising/already finalised: no more data is accepted, ever
                session.sendError("limit.exceeded", "transfer is being finalised")
                return
            }
            if (header.optLong("offset", -1L) != transfer.written) {
                session.sendError("protocol.json", "out-of-order chunk")
                return
            }
            if (data.isEmpty() || data.size > Protocol.CHUNK_SIZE) {
                session.sendError("limit.exceeded", "invalid chunk size")
                return
            }
            if (transfer.written + data.size > transfer.size) {
                session.sendError("limit.exceeded", "transfer exceeds the offered size")
                return
            }
            try {
                java.io.FileOutputStream(transfer.staging, true).use { it.write(data) }
            } catch (exc: java.io.IOException) {
                session.sendError("internal", "cannot write the staging file")
                return
            }
            transfer.written += data.size
        }
    }

    private fun rejectOffer(id: String, reason: String): JSONObject = JSONObject()
        .put("transfer_id", id).put("offset", 0).put("accept", false).put("reason", reason)

    /**
     * Per-transfer consent is the default. `filesEnabled` only means "this device accepts file
     * offers at all"; it never means "write every incoming file without asking". The offer blocks
     * (suspends) until the user taps Accept/Reject or the request expires, so a sender never gets
     * a `true` it can start streaming into.
     */
    private fun acceptOffer(session: ContinuitySession, body: JSONObject): JSONObject {
        val id = body.optString("transfer_id")
        if (!TransferPolicy.isValidTransferId(id)) return rejectOffer(id, "invalid transfer id")
        val purpose = body.optString("purpose", "file")
        if (purpose !in setOf("file", "clipboard-image")) {
            return rejectOffer(id, "unknown transfer purpose")
        }
        val mime = body.optString("mime", "application/octet-stream")
        val isImage = purpose == "clipboard-image"
        if (isImage) {
            // Image clipboard is its own opt-in and its own direction gate. It does not inherit
            // the file-transfer auto-accept setting.
            if (!store.clipboardImages || !store.clipboardEnabled || store.privacyMode ||
                store.clipboardDirection == "to_desktop" || store.clipboardDirection == "off") {
                return rejectOffer(id, "image clipboard receiving is disabled")
            }
            if (mime !in ClipboardImagePolicy.MIME_TYPES) {
                return rejectOffer(id, "image MIME type is not allowlisted")
            }
            if (body.optLong("size", -1L) > ClipboardImagePolicy.MAX_IMAGE_BYTES) {
                return rejectOffer(id, "image exceeds the 8 MiB limit")
            }
        } else if (!store.filesEnabled || store.privacyMode) {
            return rejectOffer(id, "file transfer disabled")
        }
        val peer = session.peer ?: return rejectOffer(id, "no authenticated peer")
        if (isImage && peer.caps.contains(Protocol.Caps.CLIPBOARD_IMAGES).not()) {
            return rejectOffer(id, "peer did not negotiate clipboard.images")
        }
        val name = TransferPolicy.safeName(body.optString("name"))
            ?: return rejectOffer(id, "unsafe file name")
        val size = body.optLong("size", -1L)
        if (!TransferPolicy.isValidSize(size)) return rejectOffer(id, "invalid size")
        val digest = body.optString("sha256", "")
        if (!TransferPolicy.isValidDigest(digest)) return rejectOffer(id, "invalid sha256")

        incoming[id]?.let { existing ->
            if (existing.peer != peer.fingerprint || existing.size != size ||
                !existing.digest.equals(digest, true) || existing.name != name ||
                existing.purpose != purpose || existing.mime != mime) {
                return rejectOffer(id, "transfer id reused")
            }
            return JSONObject().put("transfer_id", id).put("offset", existing.written)
                .put("accept", true)
        }

        val now = System.currentTimeMillis()
        pruneRejected(now)
        if (rejectedIds.containsKey("${peer.fingerprint}|$id")) {
            return rejectOffer(id, "transfer was declined")
        }

        // Atomic pre-approval reservation keyed (peer fingerprint, id): one consent dialog per
        // offer. Two concurrent copies cannot both wait for consent and race to create state,
        // and a second device reusing the id is told it is reserved.
        val reservationOwner = pendingOffers.putIfAbsent(id, peer.fingerprint)
        if (reservationOwner != null) {
            return if (reservationOwner != peer.fingerprint) {
                rejectOffer(id, "transfer id reserved by another device")
            } else {
                JSONObject().put("transfer_id", id).put("offset", 0).put("accept", false)
                    .put("reason", "awaiting approval")
            }
        }
        // Pending offers count toward the cap; approval-waiting offers must not bypass it.
        if (incoming.size + pendingOffers.size > TransferPolicy.MAX_CONCURRENT) {
            pendingOffers.remove(id, peer.fingerprint)
            return rejectOffer(id, "too many concurrent transfers")
        }

        val offer = OfferCard(id, peer.fingerprint, peer.name, name, size)
        // A clipboard image was already enabled by an explicit setting and is digest-verified;
        // it does not raise a second file dialog. Ordinary files still require consent unless
        // the user opted into auto-accept.
        val autoAccept = isImage || (store.filesAutoAccept && peer.trusted && peer.fingerprint.isNotEmpty())
        val rejectedByUser = !autoAccept && !awaitOfferDecision(offer)
        if (rejectedByUser) {
            pendingOffers.remove(id, peer.fingerprint)
            rejectedIds[offer.key] = now
            AppState.note("declined incoming file: $name")
            return rejectOffer(id, "rejected")
        }

        synchronized(transferLock) {
            if (incoming.size >= TransferPolicy.MAX_CONCURRENT ||
                pendingOffers.size > TransferPolicy.MAX_CONCURRENT) {
                pendingOffers.remove(id, peer.fingerprint)
                return rejectOffer(id, "too many concurrent transfers")
            }
            val root = (if (isImage) clipboardImageDir else receiveDir).canonicalFile
            root.mkdirs()
            if (!root.isDirectory) {
                pendingOffers.remove(id, peer.fingerprint)
                return rejectOffer(id, "receiving directory unavailable")
            }
            val destination = TransferPolicy.uniqueDestination(root, name)
            if (destination == null) {
                pendingOffers.remove(id, peer.fingerprint)
                return rejectOffer(id, "no free destination name")
            }
            pendingOffers.remove(id, peer.fingerprint)   // reservation became an active transfer
            val staging = File(root, ".${destination.name}.$id.part")
            if (!TransferPolicy.isInside(root, staging)) return rejectOffer(id, "path escape")

            try {
                if (staging.exists()) staging.delete()
                if (!staging.createNewFile()) error("cannot create staging file")
                // NOTE: no setReadable(false, false) here — it clears the owner read bit and
                // breaks reopening/hashing our own staged file (see Identity.kt). The file lives
                // in app-private storage and is already unreadable to other apps.
            } catch (exc: java.io.IOException) {
                return rejectOffer(id, "cannot create staging file")
            }
            incoming[id] = Incoming(id, name, size, digest.lowercase(), peer.fingerprint,
                staging, destination, purpose = purpose, mime = mime)
            AppState.note(if (isImage) "incoming clipboard image approved (${size} bytes)"
                          else "incoming file approved: $name (${size} bytes)")
            return JSONObject().put("transfer_id", id).put("offset", 0).put("accept", true)
        }
    }

    private fun pruneRejected(now: Long) {
        rejectedIds.entries.removeIf { now - it.value > REJECTED_TTL_MS }
    }

    private fun awaitOfferDecision(offer: OfferCard): Boolean {
        val approval = PendingApproval(offer)
        fileDecision[offer.key] = approval
        postOfferNotification(offer)
        return try {
            // The session read loop is a plain thread, so this waits on the caller's thread. That
            // is safe: no chunk can arrive before the offer is answered, and the 45 s cap keeps
            // the wait under the sender's 60 s offer deadline.
            runBlocking { withTimeoutOrNull(APPROVAL_TIMEOUT_MS) { approval.deferred.await() } }
                ?: false
        } finally {
            fileDecision.remove(offer.key)
            (getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager)
                .cancel(offer.notificationId)
        }
    }

    private fun postOfferNotification(offer: OfferCard) {
        val accept = PendingIntent.getBroadcast(this, offer.notificationId,
            Intent(ACTION_FILE_ACCEPT).setPackage(packageName)
                .putExtra("transfer_id", offer.id)
                .putExtra("fingerprint", offer.peerFingerprint),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val reject = PendingIntent.getBroadcast(this, offer.notificationId xor 0x5555,
            Intent(ACTION_FILE_REJECT).setPackage(packageName)
                .putExtra("transfer_id", offer.id)
                .putExtra("fingerprint", offer.peerFingerprint),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val notification = Notification.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.stat_sys_download)
            .setContentTitle("File from ${offer.peerName}")
            .setContentText("${offer.name} · ${offer.size} bytes — accept or reject")
            .setStyle(Notification.BigTextStyle().bigText(
                "${offer.peerName} wants to send \"${offer.name}\" (${offer.size} bytes). " +
                    "Nothing is written until you accept."))
            .setOngoing(true)
            .addAction(Notification.Action.Builder(0, "Accept", accept).build())
            .addAction(Notification.Action.Builder(0, "Reject", reject).build())
            .build()
        (getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager)
            .notify(offer.notificationId, notification)
    }

    private fun failTransfer(id: String, transfer: Incoming?, error: String): JSONObject {
        transfer?.staging?.delete()
        return JSONObject().put("transfer_id", id).put("ok", false).put("error", error)
    }

    private fun finishTransfer(session: ContinuitySession, body: JSONObject): JSONObject {
        val id = body.optString("transfer_id")
        if (!TransferPolicy.isValidTransferId(id)) {
            return JSONObject().put("transfer_id", id).put("ok", false)
                .put("error", "invalid transfer id")
        }
        // file.done requires the sender's digest: 64 hex characters, matching the offer. A missing
        // digest is a protocol error, never "trust the staged bytes".
        val claimed = body.optString("sha256", "")
        if (!TransferPolicy.isValidDigest(claimed)) {
            return JSONObject().put("transfer_id", id).put("ok", false)
                .put("error", "invalid sha256")
        }
        // Peer ownership is validated BEFORE anything destructive happens. A foreign trusted
        // peer must not be able to remove, fail or finalise somebody else's transfer by
        // reusing its id — and its failed attempt must not delete that other transfer's staging
        // file either.
        var finalising: Incoming? = null
        synchronized(transferLock) {
            val transfer = incoming[id]
                ?: return JSONObject().put("transfer_id", id).put("ok", false)
                    .put("error", "unknown transfer")
            if (session.peer?.fingerprint != transfer.peer) {
                session.sendError("identity.mismatch", "transfer belongs to another device")
                return JSONObject().put("transfer_id", id).put("ok", false)
                    .put("error", "transfer belongs to another device")
            }
            if (transfer.state != "receiving") {
                return JSONObject().put("transfer_id", id).put("ok", false)
                    .put("error", "transfer is being finalised")
            }
            if (transfer.written != transfer.size) {
                return JSONObject().put("transfer_id", id).put("ok", false)
                    .put("error", "transfer is incomplete")
            }
            if (!claimed.equals(transfer.digest, true)) {
                return failTransfer(id, transfer, "offered digest changed")
            }
            // Atomic transition receiving → finalising while every chunk handler holds the same
            // lock: no chunk can be written past this point, and no late chunk can re-enter
            // because the record is gone from ``incoming``.
            transfer.state = "finalising"
            incoming.remove(id)
            finalising = transfer
        }
        val transfer = finalising
            ?: return JSONObject().put("transfer_id", id).put("ok", false)
                .put("error", "unknown transfer")
        val measured = try {
            TransferPolicy.digestOf(transfer.staging)
        } catch (exc: java.io.IOException) {
            return failTransfer(id, transfer, "cannot read the staging file")
        }
        if (measured.first != transfer.size || !measured.second.equals(transfer.digest, true)) {
            return failTransfer(id, transfer, "size or checksum mismatch")
        }
        if (transfer.purpose == "clipboard-image") {
            val data = try {
                transfer.staging.readBytes()
            } catch (exc: java.io.IOException) {
                return failTransfer(id, transfer, "cannot read the staged image")
            }
            when (val decision = ClipboardImagePolicy.inspect(data, transfer.mime)) {
                is ImageDecision.Reject -> return failTransfer(id, transfer, decision.reason)
                is ImageDecision.Accept -> {
                    if (!setClipboardImage(transfer.staging, decision.image)) {
                        return failTransfer(id, transfer, "could not place the image on the clipboard")
                    }
                    lastClipboardDigest = decision.image.digest
                    transfer.staging.delete()
                    AppState.note("clipboard image applied (${decision.image.width}x${decision.image.height})")
                    return JSONObject().put("transfer_id", id).put("ok", true)
                        .put("sha256", decision.image.digest).put("path", "").put("clipboard", true)
                }
            }
        }
        val root = receiveDir.canonicalFile
        if (!TransferPolicy.isInside(root, transfer.staging)) {
            return failTransfer(id, transfer, "staging file escaped the receive directory")
        }
        return try {
            var destination = transfer.destination
            var attempts = 0
            // ATOMIC_MOVE without REPLACE_EXISTING fails if the name appeared meanwhile; pick a
            // new free name instead of ever overwriting a file the user already has.
            while (true) {
                if (destination.exists()) {
                    destination = TransferPolicy.uniqueDestination(root, transfer.name)
                        ?: return failTransfer(id, transfer, "no free destination name")
                }
                try {
                    java.nio.file.Files.move(
                        transfer.staging.toPath(), destination.toPath(),
                        java.nio.file.StandardCopyOption.ATOMIC_MOVE
                    )
                    break
                } catch (exc: java.nio.file.FileAlreadyExistsException) {
                    if (++attempts >= 1000) return failTransfer(id, transfer, "no free destination name")
                }
            }
            AppState.note("received ${destination.name}")
            JSONObject().put("transfer_id", id).put("ok", true)
                .put("sha256", measured.second).put("path", destination.absolutePath)
        } catch (exc: java.io.IOException) {
            failTransfer(id, transfer, "cannot finalize the file")
        }
    }

    // ------------------------------------------------------------------ actions
    fun pushClipboard() {
        val session = trustedSession() ?: run { note("no paired desktop"); return }
        scope.launch {
            // Do not read text or images unless outgoing clipboard policy permits it.
            if (!store.clipboardEnabled || store.privacyMode ||
                store.clipboardDirection == "to_phone" || store.clipboardDirection == "off") {
                note("clipboard sending is disabled")
                return@launch
            }
            // A pending image is handled only when the user enabled the image clipboard. Text
            // continues to work exactly as before when the setting is off or the clip is text.
            val image = if (store.clipboardImages) readClipboardImage() else null
            if (image != null) {
                sendFileInSession(session, image.uri, "clipboard-image", image.mime)
                return@launch
            }
            val local = readClipboard()
            if (local == null) {
                note("clipboard is empty or unavailable")
                return@launch
            }
            val decision = ClipboardPolicy.outgoing(
                text = local.text,
                flaggedSensitive = local.sensitive,
                enabled = store.clipboardEnabled,
                direction = store.clipboardDirection,
                privacyMode = store.privacyMode,
                allowSensitive = store.clipboardAllowSensitive,
            )
            if (decision is ClipboardDecision.Reject) {
                note(decision.reason)
                return@launch
            }
            decision as ClipboardDecision.Accept
            if (decision.digest == lastClipboardDigest) {
                note("clipboard unchanged since the last sync")
                return@launch
            }
            val reply = session.request(
                Protocol.Msg.CLIPBOARD_SET,
                JSONObject().put("kind", "text").put("data", decision.text)
                    .put("digest", decision.digest).put("sensitive", decision.sensitive)
            )
            val applied = reply?.optJSONObject("body")?.optBoolean("applied") == true
            if (applied) lastClipboardDigest = decision.digest
            note(if (applied) "clipboard sent" else "clipboard rejected by the desktop")
        }
    }

    fun sendFile(uri: Uri) {
        val session = trustedSession() ?: run { note("no paired desktop"); return }
        scope.launch { sendFileInSession(session, uri) }
    }

    /** Share-sheet multi-select: one offer per file, sent in order over the same session. */
    fun sendFiles(uris: List<Uri>) {
        if (uris.isEmpty()) return
        val session = trustedSession() ?: run { note("no paired desktop"); return }
        scope.launch {
            uris.forEach { uri ->
                if (cancelTransfers) return@launch
                sendFileInSession(session, uri)
            }
        }
    }

    private suspend fun sendFileInSession(session: ContinuitySession, uri: Uri,
                                          purpose: String = "file",
                                          mimeOverride: String? = null,
                                          requestId: String = "") {
        try {
        run {
            val resolver = contentResolver
            var name = "shared-file"
            var size = 0L
            resolver.query(uri, null, null, null, null)?.use { cursor ->
                val nameIndex = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                val sizeIndex = cursor.getColumnIndex(OpenableColumns.SIZE)
                if (cursor.moveToFirst()) {
                    if (nameIndex >= 0) name = cursor.getString(nameIndex) ?: name
                    if (sizeIndex >= 0) size = cursor.getLong(sizeIndex)
                }
            }
            // Stream to a private spool file while hashing: never load a whole file into memory.
            val spool = File.createTempFile("outgoing-", ".part", cacheDir)
            val digest = MessageDigest.getInstance("SHA-256")
            val limit = if (purpose in setOf("clipboard-image", "camera-photo"))
                ClipboardImagePolicy.MAX_IMAGE_BYTES.toLong()
            else TransferPolicy.MAX_FILE_SIZE
            var total = 0L
            try {
                val input = resolver.openInputStream(uri)
                    ?: run { note("cannot read the selected file"); return }
                input.use { source ->
                    java.io.FileOutputStream(spool).use { sink ->
                        val buffer = ByteArray(Protocol.CHUNK_SIZE)
                        while (true) {
                            if (cancelTransfers) {
                                note("file send cancelled")
                                return
                            }
                            val read = source.read(buffer)
                            if (read < 0) break
                            total += read
                            if (total > limit) {
                                note(if (purpose in setOf("clipboard-image", "camera-photo"))
                                    "image is larger than the 8 MiB limit"
                                else "file is larger than the 8 GiB limit")
                                return
                            }
                            digest.update(buffer, 0, read)
                            sink.write(buffer, 0, read)
                        }
                    }
                }
                val sha = digest.digest().joinToString("") { "%02x".format(it) }
                val mime = mimeOverride ?: resolver.getType(uri) ?: "application/octet-stream"
                lastSentTransferId = ""
                lastSentSha = sha
                lastSentOk = false
                if (purpose in setOf("clipboard-image", "camera-photo")) {
                    when (val decision = ClipboardImagePolicy.inspect(spool.readBytes(), mime)) {
                        is ImageDecision.Reject -> {
                            note(decision.reason)
                            return
                        }
                        is ImageDecision.Accept -> Unit
                    }
                }
                val safeName = when (purpose) {
                    "clipboard-image" -> "clipboard.${ClipboardImagePolicy.extension(mime)}"
                    "camera-photo" -> "capture-${requestId.take(8)}.jpg"
                    else -> TransferPolicy.safeName(name) ?: "shared-file"
                }
                AppState.transfer.value = TransferProgress(safeName, 0L, total, true)
                val accepted = session.request(
                    Protocol.Msg.FILE_OFFER,
                    JSONObject().put("transfer_id", java.util.UUID.randomUUID().toString())
                        .put("name", safeName).put("size", total)
                        .put("sha256", sha).put("mime", mime).put("purpose", purpose)
                        .put("request_id", requestId)
                )?.optJSONObject("body")
                if (accepted == null || !accepted.optBoolean("accept", false)) {
                    note("desktop declined the file")
                    AppState.transfer.value = null
                    return
                }
                val transferId = accepted.optString("transfer_id")
                lastSentTransferId = transferId
                var offset = accepted.optLong("offset", 0L)
                if (offset < 0 || offset > total) {
                    note("desktop sent an invalid resume offset")
                    AppState.transfer.value = null
                    return
                }
                java.io.FileInputStream(spool).use { stream ->
                    stream.channel.position(offset)
                    var lastReported = -1L
                    while (offset < total) {
                        if (cancelTransfers) {
                            note("file send cancelled")
                            AppState.transfer.value = null
                            return
                        }
                        val want = minOf(Protocol.CHUNK_SIZE.toLong(), total - offset).toInt()
                        val chunk = ByteArray(want)
                        var read = 0
                        while (read < want) {
                            val n = stream.read(chunk, read, want - read)
                            if (n < 0) break
                            read += n
                        }
                        if (read <= 0) break
                        session.sendBlob(
                            JSONObject().put("type", Protocol.Msg.FILE_CHUNK)
                                .put("transfer_id", transferId).put("offset", offset),
                            if (read == want) chunk else chunk.copyOf(read)
                        )
                        offset += read
                        if (offset - lastReported >= 1_048_576 || offset == total) {
                            lastReported = offset
                            AppState.transfer.value = TransferProgress(safeName, offset, total, true)
                        }
                    }
                }
                val result = session.request(
                    Protocol.Msg.FILE_DONE,
                    JSONObject().put("transfer_id", transferId).put("sha256", sha),
                    timeoutMs = 120_000
                )?.optJSONObject("body")
                val ok = result?.optBoolean("ok") == true
                lastSentOk = ok
                note(if (ok) "file sent" else "file transfer failed")
                AppState.transfer.value = TransferProgress(safeName, total, total, false, !ok)
            } finally {
                spool.delete()
            }
        }
        } catch (exc: Exception) {
            // A revoked content URI, a provider that died, or an I/O error must become a visible
            // failure, never an unhandled coroutine exception.
            note("file send failed: ${exc.message ?: exc.javaClass.simpleName}")
            AppState.transfer.value = null
        }
    }

    /** Called only after the visible capture activity returned a selected/captured image. */
    fun completeCamera(requestId: String, uri: Uri) {
        val request = cameraRequest
        if (request == null || request.requestId != requestId) {
            note("camera result does not match an active request")
            return
        }
        cameraRequest = null
        AppState.pendingCamera.value = null
        val session = trustedSession()
        if (session == null) {
            note("camera result discarded: no paired desktop")
            return
        }
        scope.launch {
            val data = runCatching {
                contentResolver.openInputStream(uri)?.use { it.readBytes() }
            }.getOrNull()
            if (data == null || data.size > ClipboardImagePolicy.MAX_IMAGE_BYTES) {
                note("camera result discarded: unreadable or too large")
                sendCameraResult(session, requestId, false, "invalid capture")
                return@launch
            }
            when (ClipboardImagePolicy.inspect(data, "image/jpeg")) {
                is ImageDecision.Reject -> {
                    note("camera result discarded: not a bounded JPEG")
                    sendCameraResult(session, requestId, false, "invalid capture")
                    return@launch
                }
                is ImageDecision.Accept -> Unit
            }
            sendFileInSession(session, uri, "camera-photo", "image/jpeg", requestId)
            sendCameraResult(session, requestId, lastSentOk,
                if (lastSentOk) "" else "transfer failed")
            note(if (lastSentOk) "camera image sent to desktop"
            else "camera image could not be sent")
        }
    }

    fun cancelCamera(requestId: String) {
        val request = cameraRequest ?: return
        if (request.requestId != requestId) return
        cameraRequest = null
        AppState.pendingCamera.value = null
        val session = trustedSession() ?: return
        scope.launch { sendCameraResult(session, requestId, false, "cancelled on the phone") }
    }

    private suspend fun sendCameraResult(session: ContinuitySession, requestId: String,
                                         ok: Boolean, reason: String) {
        runCatching {
            session.request(Protocol.Msg.CAMERA_RESULT, JSONObject()
                .put("request_id", requestId).put("ok", ok).put("reason", reason)
                .put("sha256", lastSentSha).put("transfer_id", lastSentTransferId))
        }
    }

    /** Send a validated pointer event. The touchpad is opt-in in the phone privacy page. */
    fun sendPointer(action: String, dx: Int = 0, dy: Int = 0) {
        val session = trustedSession() ?: run { note("no paired desktop"); return }
        if (!store.remoteInputEnabled) { note("remote input is off"); return }
        if (session.peer?.caps?.contains(Protocol.Caps.INPUT_TOUCHPAD) != true) {
            note("desktop did not advertise input.touchpad")
            return
        }
        scope.launch {
            runCatching {
                session.send(Protocol.Msg.INPUT_POINTER,
                    JSONObject().put("action", action).put("dx", dx).put("dy", dy))
            }.onFailure { note("pointer event failed") }
        }
    }

    fun sendKey(key: String) {
        val session = trustedSession() ?: return
        if (!store.remoteInputEnabled) return
        scope.launch {
            runCatching { session.send(Protocol.Msg.INPUT_KEY, JSONObject().put("key", key)) }
                .onFailure { note("key event failed") }
        }
    }

    fun sendText(text: String) {
        val session = trustedSession() ?: return
        if (!store.remoteInputEnabled || text.isBlank() || text.length > 2000) return
        scope.launch {
            runCatching { session.send(Protocol.Msg.INPUT_TEXT, JSONObject().put("text", text)) }
                .onFailure { note("text input failed") }
        }
    }

    fun sendPresenter(action: String) {
        val session = trustedSession() ?: return
        if (!store.remoteInputEnabled) return
        if (session.peer?.caps?.contains(Protocol.Caps.PRESENTER_CONTROL) != true) {
            note("desktop did not advertise presenter.control")
            return
        }
        scope.launch {
            runCatching {
                session.send(Protocol.Msg.PRESENTER_COMMAND, JSONObject().put("action", action))
            }.onFailure { note("presenter action failed") }
        }
    }

    fun syncNotes() {
        val session = trustedSession() ?: run { note("no paired desktop"); return }
        if (!store.notesEnabled || store.privacyMode) { note("notes sync is off"); return }
        scope.launch {
            val reply = runCatching {
                session.request(Protocol.Msg.NOTES_SYNC, notes.syncPayload())
            }.getOrNull()
            val body = reply?.optJSONObject("body")
            if (body == null) { note("notes sync failed"); return@launch }
            val merged = runCatching { notes.merge(body) }.getOrNull()
            note("notes synced: ${merged?.applied ?: 0} update(s), " +
                "${merged?.conflicts ?: 0} conflict(s)")
            AppState.notesVersion.value++
        }
    }

    // ------------------------------------------------------------------ folder sync

    @Volatile
    private var syncRunning = false

    /**
     * Ask the paired desktop to plan one sync pass for the selected SAF folder.
     *
     * The desktop decides every op and authorizes deletions; this side only performs the ops it
     * receives and reports what actually succeeded. No path is ever derived from a raw filesystem
     * location: the persisted tree grant is the only way in.
     */
    fun syncNow() {
        val session = trustedSession() ?: run { note("no paired desktop"); return }
        if (!store.syncEnabled || store.privacyMode) { note("folder sync is off"); return }
        val tree = store.syncRootUri
        if (tree.isEmpty()) { note("choose a phone folder for sync first"); return }
        if (session.peer?.caps?.contains(Protocol.Caps.SYNC_FOLDERS) != true) {
            note("the desktop did not advertise sync.folders; set its sync folder first")
            return
        }
        if (syncRunning) { note("a folder sync is already running"); return }
        syncRunning = true
        AppState.syncState.value = SyncState(true, "scanning the phone folder")
        scope.launch {
            try {
                val summary = runSync(session, tree)
                AppState.syncState.value = SyncState(false, summary)
                note("folder sync: $summary")
            } catch (exc: Exception) {
                AppState.syncState.value = SyncState(false, "failed")
                note("folder sync failed: ${exc.message ?: exc.javaClass.simpleName}")
            } finally {
                syncRunning = false
            }
        }
    }

    private suspend fun runSync(session: ContinuitySession, tree: String): String {
        val saf = SyncStore(this, Uri.parse(tree))
        val rootId = SyncPolicy.rootId(tree)
        val manifest = withContext(Dispatchers.IO) { saf.scan(rootId) }
            ?: throw IllegalStateException("the folder could not be read or exceeds a limit")
        val reply = session.request(
            Protocol.Msg.SYNC_MANIFEST, JSONObject(manifest.toString()), 120_000
        ) ?: throw IllegalStateException("the desktop did not answer")
        val body = reply.optJSONObject("body")
            ?: throw IllegalStateException("the desktop sent no plan")
        if (!body.optBoolean("approved", false)) {
            return "declined on the desktop: " + body.optString("reason", "no reason")
        }
        if (body.optBoolean("no_changes", false)) return "everything is already in sync"
        val runId = body.optString("run_id")
        if (!UUID_PATTERN.matches(runId)) throw IllegalStateException("invalid run id")
        val ops = SyncPolicy.parseOps(body.optJSONArray("phone_ops"))
            ?: throw IllegalStateException("the desktop sent an invalid plan")

        val entries = mutableMapOf<String, SyncPolicy.Entry>()
        manifest.optJSONArray("entries")?.let { array ->
            for (index in 0 until array.length()) {
                val item = array.optJSONObject(index) ?: continue
                val rel = item.optString("rel")
                entries[rel] = SyncPolicy.Entry(
                    rel, item.optLong("size"), item.optString("sha256"), item.optLong("mtime_ns")
                )
            }
        }
        val applied = JSONArray()
        val failed = JSONArray()
        val appliedOps = ArrayList<SyncPolicy.SyncOp>()
        val cache = File(cacheDir, "sync").apply { mkdirs() }
        var downloaded = 0
        var uploaded = 0
        var deleted = 0
        var renamed = 0
        val ordered = ops.sortedBy {
            when (it.op) {
                "phone_rename" -> 0
                "phone_write" -> 1
                "desktop_write" -> 2
                else -> 3
            }
        }
        for (op in ordered) {
            val error = applySyncOp(session, saf, runId, op, cache)
            val record = JSONObject().put("op", op.op)
                .put("rel", if (op.op == "phone_rename") op.from else op.rel)
            if (error == null) {
                applied.put(record)
                appliedOps += op
                when (op.op) {
                    "phone_write" -> downloaded++
                    "desktop_write" -> uploaded++
                    "phone_delete" -> deleted++
                    "phone_rename" -> renamed++
                }
            } else {
                failed.put(record.put("message", error.take(200)))
            }
        }
        SyncPolicy.applyApplied(entries, appliedOps)
        val final = SyncPolicy.manifest(rootId, saf.folderLabel(), entries.values.toList())
        val result = session.request(
            Protocol.Msg.SYNC_APPLY,
            JSONObject().put("run_id", runId).put("applied", applied)
                .put("failed", failed)
                .put("manifest", final ?: JSONObject()),
            120_000
        )
        if (result?.optJSONObject("body")?.optBoolean("ok") != true) {
            throw IllegalStateException("the desktop did not record the result")
        }
        cache.listFiles()?.forEach { it.delete() }
        return "$downloaded downloaded, $uploaded sent, $renamed renamed, " +
            "$deleted removed, ${failed.length()} failed"
    }

    private suspend fun applySyncOp(session: ContinuitySession, saf: SyncStore,
                                    runId: String, op: SyncPolicy.SyncOp,
                                    cache: File): String? = when (op.op) {
        "phone_rename" -> if (withContext(Dispatchers.IO) { saf.move(op.from, op.rel) }) null
                          else "rename failed"
        "phone_delete" -> if (withContext(Dispatchers.IO) { saf.delete(op.rel) }) null
                          else "delete failed"
        "phone_write" -> downloadToSaf(session, saf, runId, op, cache)
        "desktop_write" -> uploadFromSaf(session, saf, runId, op, cache)
        else -> "unknown op"
    }

    private suspend fun downloadToSaf(session: ContinuitySession, saf: SyncStore, runId: String,
                                      op: SyncPolicy.SyncOp, cache: File): String? {
        val temp = File.createTempFile("down-", ".part", cache)
        return try {
            val digest = MessageDigest.getInstance("SHA-256")
            var offset = 0L
            temp.outputStream().use { output ->
                while (offset < op.size) {
                    val length = SyncPolicy.chunkFor(op.size - offset)
                    val reply = session.request(Protocol.Msg.SYNC_READ, JSONObject()
                        .put("run_id", runId).put("rel", op.rel)
                        .put("offset", offset).put("length", length), 60_000)
                        ?: return "read failed at $offset"
                    val encoded = reply.optJSONObject("body")?.optString("data") ?: ""
                    if (encoded.isEmpty()) return "empty chunk at $offset"
                    val data = runCatching {
                        Base64.decode(encoded, Base64.NO_WRAP)
                    }.getOrNull() ?: return "invalid chunk encoding"
                    if (data.isEmpty() || data.size > length) return "invalid chunk size"
                    if (offset + data.size > op.size) return "chunk exceeds the plan"
                    output.write(data)
                    digest.update(data)
                    offset += data.size
                }
            }
            val actual = digest.digest().joinToString("") { "%02x".format(it) }
            if (actual != op.sha256) return "checksum mismatch"
            if (!withContext(Dispatchers.IO) { saf.importFile(op.rel, temp, op.replace) }) {
                return "write failed"
            }
            null
        } finally {
            temp.delete()
        }
    }

    private suspend fun uploadFromSaf(session: ContinuitySession, saf: SyncStore, runId: String,
                                      op: SyncPolicy.SyncOp, cache: File): String? {
        val temp = File.createTempFile("up-", ".part", cache)
        return try {
            if (!withContext(Dispatchers.IO) { saf.exportFile(op.rel, temp) }) {
                return "read failed"
            }
            if (temp.length() != op.size) return "file size changed"
            val digest = MessageDigest.getInstance("SHA-256")
            temp.inputStream().use { input ->
                val buffer = ByteArray(SyncPolicy.CHUNK)
                while (true) {
                    val read = input.read(buffer)
                    if (read <= 0) break
                    digest.update(buffer, 0, read)
                }
            }
            if (digest.digest().joinToString("") { "%02x".format(it) } != op.sha256) {
                return "content changed"
            }
            temp.inputStream().use { input ->
                var offset = 0L
                while (offset < op.size) {
                    val want = SyncPolicy.chunkFor(op.size - offset)
                    val chunk = ByteArray(want)
                    var read = 0
                    while (read < want) {
                        val count = input.read(chunk, read, want - read)
                        if (count < 0) break
                        read += count
                    }
                    if (read <= 0) return "short read at $offset"
                    session.sendBlob(JSONObject()
                        .put("type", Protocol.Msg.SYNC_CHUNK)
                        .put("run_id", runId).put("rel", op.rel).put("offset", offset),
                        if (read == want) chunk else chunk.copyOf(read))
                    offset += read
                }
            }
            val reply = session.request(Protocol.Msg.SYNC_PUT_DONE, JSONObject()
                .put("run_id", runId).put("rel", op.rel)
                .put("size", op.size).put("sha256", op.sha256), 120_000)
            if (reply?.optJSONObject("body")?.optBoolean("ok") == true) null
            else "the desktop rejected the upload"
        } finally {
            temp.delete()
        }
    }

    fun ringDesktop() {
        val session = trustedSession() ?: return
        scope.launch {
            session.request(Protocol.Msg.FIND_RING, JSONObject().put("duration_s", 10))
            note("asked the desktop to ring")
        }
    }

    /**
     * The currently authenticated, trusted desktop session. Also used by [NotificationRelay];
     * sessions stay owned by the service, this only hands out the reference for event dispatch.
     */
    fun trustedSession(): ContinuitySession? =
        sessions.firstOrNull { it.peer?.trusted == true }

    /**
     * Send a validated media snapshot to the connected desktop. Called by [MediaRelay] on every
     * playback/metadata change; disabled or privacy mode drops it before it leaves the device.
     */
    internal fun submitMediaState(state: JSONObject?) {
        val session = trustedSession() ?: return
        if (state == null || !store.mediaEnabled || store.privacyMode) {
            // An ended/lost/disabled session must clear the desktop rather than leave the last
            // title on screen forever. Send a clear once, never a stream of empty states.
            if (mediaPublished) {
                mediaPublished = false
                scope.launch { runCatching { session.send(Protocol.Msg.MEDIA_CLEAR, JSONObject()) } }
            }
            return
        }
        mediaPublished = true
        scope.launch {
            runCatching { session.send(Protocol.Msg.MEDIA_STATE, state) }
        }
    }

    private data class LocalClipboard(val text: String, val sensitive: Boolean)
    private data class LocalImage(val uri: Uri, val mime: String)

    /**
     * Called only from explicit Push clipboard action (or a user-tapped Continuity tile).
     * Prefer ClipboardManager; when Android denies its background read, optional Shizuku shell
     * Binder access reads text once. No listener or polling is registered.
     */
    private suspend fun readClipboard(): LocalClipboard? {
        val foregroundResult = readClipboardWithAppIdentity()
        if (foregroundResult != null || !store.shizukuClipboardEnabled) return foregroundResult
        val bridge = (application as? dev.continuity.app.ContinuityApp)?.shizukuClipboard
            ?: return null
        return when (val result = bridge.readPrimaryText()) {
            is ShizukuClipboardReadDecision.Text -> LocalClipboard(result.text, result.sensitive)
            ShizukuClipboardReadDecision.Empty -> null
            is ShizukuClipboardReadDecision.Unavailable -> {
                note("Shizuku clipboard read unavailable (${result.reason})")
                null
            }
        }
    }

    /** Public API path succeeds while the app owns foreground clipboard access. */
    private fun readClipboardWithAppIdentity(): LocalClipboard? = runCatching {
        val manager = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        val clip = manager.primaryClip ?: return@runCatching null
        if (clip.itemCount == 0) return@runCatching null
        val text = clip.getItemAt(0).text?.toString() ?: return@runCatching null
        val flagged = manager.primaryClipDescription?.extras
            ?.getBoolean(ClipDescription.EXTRA_IS_SENSITIVE, false) ?: false
        LocalClipboard(text, flagged)
    }.getOrNull()

    /**
     * Foreground-only image clipboard read. The URI is the only content read; the MIME label is
     * checked here and the bytes are validated again after they are streamed to a private spool.
     */
    private fun readClipboardImage(): LocalImage? = runCatching {
        val manager = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        val clip = manager.primaryClip ?: return@runCatching null
        if (clip.itemCount == 0) return@runCatching null
        val description = manager.primaryClipDescription ?: return@runCatching null
        if (!description.hasMimeType("image/*")) return@runCatching null
        val mime = description.getMimeType(0)
        if (mime !in ClipboardImagePolicy.MIME_TYPES) return@runCatching null
        val uri = clip.getItemAt(0).uri ?: return@runCatching null
        LocalImage(uri, mime)
    }.getOrNull()

    /** Publish a verified private image through an app-owned content URI, never a raw file path. */
    private fun setClipboardImage(source: File, image: ValidatedImage): Boolean {
        return runCatching {
            runBlocking(Dispatchers.Main.immediate) {
                withTimeoutOrNull(2_000L) {
                    clipboardImageDir.mkdirs()
                    val target = File(clipboardImageDir,
                        "clipboard-${System.currentTimeMillis()}.${ClipboardImagePolicy.extension(image.mime)}")
                    source.copyTo(target, overwrite = false)
                    val uri = FileProvider.getUriForFile(
                        this@ContinuityService, "$packageName.files", target)
                    val clip = ClipData.newUri(contentResolver, "Continuity image", uri)
                    val manager = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                    manager.setPrimaryClip(clip)
                    val previous = clipboardImageFile
                    clipboardImageFile = target
                    previous?.delete()
                    true
                } ?: false
            }
        }.getOrDefault(false)
    }

    /**
     * Sets the clipboard and waits for the main-thread write to finish. The old version fired the
     * write on the main looper and returned ``true`` unconditionally; a failed or never-executed
     * write must be reported as failure instead of claiming success.
     */
    private fun setClipboard(text: String, sensitive: Boolean): Boolean {
        return runCatching {
            runBlocking(Dispatchers.Main.immediate) {
                kotlinx.coroutines.withTimeoutOrNull(2_000L) {
                    val manager = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                    val clip = ClipData.newPlainText("Continuity", text)
                    if (sensitive) {
                        // Mark it for other apps too, so a sensitive handoff is not previewed.
                        clip.description.extras = android.os.PersistableBundle().apply {
                            putBoolean(ClipDescription.EXTRA_IS_SENSITIVE, true)
                        }
                    }
                    manager.setPrimaryClip(clip)
                    true
                } ?: false
            }
        }.getOrDefault(false)
    }

    private fun ring(seconds: Int) {
        val uri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM)
        val ringtone = RingtoneManager.getRingtone(this, uri) ?: return
        ringtone.play()
        Handler(Looper.getMainLooper()).postDelayed({ runCatching { ringtone.stop() } },
            seconds.coerceIn(1, 30) * 1000L)
    }

    /**
     * Deliver a user-visible handoff. Android 10+ blocks a background activity start, so when the
     * app is not visible this posts a notification whose PendingIntent opens the same intent after
     * an explicit tap. Nothing is placed or sent from here.
     */
    private fun deliverComms(intent: Intent, title: String, message: String): String {
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        if (AppState.activityVisible) {
            val opened = runCatching { startActivity(intent) }.isSuccess
            if (opened) return "opened"
        }
        val pending = PendingIntent.getActivity(this, 0, intent,
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val notification = Notification.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.stat_sys_phone_call)
            .setContentTitle(title)
            .setContentText(message)
            .setContentIntent(pending)
            .setAutoCancel(true)
            .build()
        (getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager)
            .notify(COMMS_NOTIFICATION_ID, notification)
        return "notification"
    }

    /** Bounded lookup: at most ten name/number pairs, no full address book leaves the phone. */
    private fun lookupContacts(query: String): JSONArray {
        val results = JSONArray()
        val projection = arrayOf(ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME,
                                 ContactsContract.CommonDataKinds.Phone.NUMBER)
        val selection = "${ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME} LIKE ?"
        runCatching {
            contentResolver.query(
                ContactsContract.CommonDataKinds.Phone.CONTENT_URI,
                projection, selection, arrayOf("%${query}%"),
                "${ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME} ASC"
            )?.use { cursor ->
                val nameIndex = cursor.getColumnIndexOrThrow(
                    ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME)
                val numberIndex = cursor.getColumnIndexOrThrow(
                    ContactsContract.CommonDataKinds.Phone.NUMBER)
                while (cursor.moveToNext() && results.length() < 10) {
                    val name = cursor.getString(nameIndex) ?: continue
                    val number = CommsPolicy.normalizeNumber(cursor.getString(numberIndex)) ?: continue
                    results.put(JSONObject().put("name", name.take(120)).put("number", number))
                }
            }
        }
        return results
    }

    private fun openHandoffNotification(url: String, title: String) {
        val intent = Intent(Intent.ACTION_VIEW, Uri.parse(url)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        val pending = PendingIntent.getActivity(this, url.hashCode(), intent,
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val notification = Notification.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.stat_sys_upload_done)
            .setContentTitle(title.ifBlank { "Link from your computer" })
            .setContentText(url)
            .setContentIntent(pending)
            .setAutoCancel(true)
            .build()
        (getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager)
            .notify(url.hashCode(), notification)
    }

    /**
     * Apply DND only through the platform policy API. The phone keeps the timer and restores the
     * exact previous filter. A zero duration leaves the state until the user or desktop changes it.
     */
    private fun applyDnd(enabled: Boolean, durationSeconds: Int): JSONObject {
        val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        dndRestore?.let(dndHandler::removeCallbacks)
        dndRestore = null
        val previous = manager.currentInterruptionFilter
        val target = if (enabled) NotificationManager.INTERRUPTION_FILTER_PRIORITY
                     else NotificationManager.INTERRUPTION_FILTER_ALL
        manager.setInterruptionFilter(target)
        if (enabled && durationSeconds > 0) {
            val restore = Runnable {
                runCatching { manager.setInterruptionFilter(previous) }
                dndRestore = null
            }
            dndRestore = restore
            dndHandler.postDelayed(restore, durationSeconds * 1000L)
        }
        AppState.note(if (enabled) "phone DND enabled by paired desktop"
                      else "phone DND disabled by paired desktop")
        return JSONObject().put("ok", true).put("enabled", enabled)
            .put("filter", target).put("previous", previous)
            .put("restore_in_s", durationSeconds)
    }

    /** Measured, not asserted: the network type and foreground state come from the platform. */
    private fun batteryStatus(): JSONObject {
        val manager = getSystemService(Context.BATTERY_SERVICE) as BatteryManager
        val connectivity = getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        val capabilities = connectivity.getNetworkCapabilities(connectivity.activeNetwork)
        val network = when {
            capabilities == null -> "unknown"
            capabilities.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) -> "wifi"
            capabilities.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) -> "cellular"
            capabilities.hasTransport(NetworkCapabilities.TRANSPORT_BLUETOOTH) -> "bluetooth"
            capabilities.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET) -> "ethernet"
            else -> "other"
        }
        return JSONObject()
            .put("battery", JSONObject()
                .put("level", manager.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY))
                .put("charging", manager.isCharging))
            .put("network", network)
            .put("app_version", "0.1.0")
            .put("foreground", AppState.activityVisible)
    }

    private fun statusJson(port: Int): JSONObject = JSONObject()
        .put("running", running.get())
        .put("port", port)
        .put("device", JSONObject().put("name", store.deviceName.ifBlank { identity.name })
            .put("fingerprint", identity.fingerprint))
        .put("sessions", sessions.size)
        .put("clipboard_enabled", store.clipboardEnabled)
        .put("notifications_enabled", store.notificationsEnabled)
        .put("media_enabled", store.mediaEnabled)
        .put("privacy_mode", store.privacyMode)

    private fun note(message: String) {
        android.util.Log.i("Continuity", message)
        AppState.note(message)
    }

    // ------------------------------------------------------------------ notifications
    private fun createChannel() {
        val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        manager.createNotificationChannel(
            NotificationChannel(CHANNEL_ID, getString(dev.continuity.app.R.string.service_channel),
                NotificationManager.IMPORTANCE_LOW)
        )
    }

    private fun buildNotification(text: String): Notification {
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        return Notification.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.stat_sys_data_bluetooth)
            .setContentTitle(getString(dev.continuity.app.R.string.service_title))
            .setContentText(text)
            .setContentIntent(open)
            .setOngoing(true)
            .build()
    }

    private fun updateNotification(text: String) {
        runCatching {
            (getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager)
                .notify(NOTIFICATION_ID, buildNotification(text))
        }
    }

    companion object {
        const val CHANNEL_ID = "connection"
        const val NOTIFICATION_ID = 1001
        const val COMMS_NOTIFICATION_ID = 1002
        const val ACTION_CONNECT = "dev.continuity.app.CONNECT"
        const val ACTION_PUSH_CLIPBOARD = "dev.continuity.app.PUSH_CLIPBOARD"
        const val ACTION_RING_DESKTOP = "dev.continuity.app.RING_DESKTOP"
        const val ACTION_SEND_FILE = "dev.continuity.app.SEND_FILE"
        const val ACTION_SEND_FILES = "dev.continuity.app.SEND_FILES"
        const val ACTION_SYNC_NOW = "dev.continuity.app.SYNC_NOW"
        const val ACTION_REFRESH_CALL_STATE = "dev.continuity.app.REFRESH_CALL_STATE"
        const val ACTION_CANCEL_TRANSFERS = "dev.continuity.app.CANCEL_TRANSFERS"
        const val ACTION_STOP = "dev.continuity.app.STOP"
        const val ACTION_CAMERA_REQUEST = "dev.continuity.app.CAMERA_REQUEST"
        const val ACTION_FILE_ACCEPT = "dev.continuity.app.FILE_ACCEPT"
        const val ACTION_FILE_REJECT = "dev.continuity.app.FILE_REJECT"
        const val APPROVAL_TIMEOUT_MS = 45_000L
        const val STATUS_TELEMETRY_INTERVAL_MS = 5 * 60 * 1000L
        const val REJECTED_TTL_MS = 600_000L
        private val PASSWORD = "continuity".toCharArray()
        private val UUID_PATTERN = Regex(
            "^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-5][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}$")

        @Volatile
        var current: ContinuityService? = null
            private set
    }

    init {
        current = this
    }
}
