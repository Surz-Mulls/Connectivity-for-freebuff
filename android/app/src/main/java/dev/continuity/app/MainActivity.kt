package dev.continuity.app

import android.Manifest
import android.app.DatePickerDialog
import android.content.Intent
import android.graphics.Bitmap
import android.net.Uri
import android.os.Build
import android.os.PowerManager
import android.os.Bundle
import android.provider.Settings
import android.content.pm.PackageManager
import android.util.Size
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.FileProvider
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.ScrollableTabRow
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Tab
import androidx.compose.material3.TabRow
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.documentfile.provider.DocumentFile
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import dev.continuity.app.core.AppState
import dev.continuity.app.core.CameraCaptureRequest
import dev.continuity.app.core.ContinuityService
import dev.continuity.app.core.DesktopTarget
import dev.continuity.app.core.MediaRelay
import dev.continuity.app.core.NotesStore
import dev.continuity.app.core.NotificationRelay
import dev.continuity.app.core.PhotoShelf
import dev.continuity.app.core.PairingLink
import dev.continuity.app.core.PendingShare
import dev.continuity.app.core.ScanPolicy
import dev.continuity.app.core.ScanStore
import dev.continuity.app.core.Store
import dev.continuity.app.core.ShizukuClipboardBridge
import dev.continuity.app.core.SyncState
import dev.continuity.app.core.TransferProgress
import dev.continuity.app.ui.Theme
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId

class MainActivity : ComponentActivity() {

    override fun onResume() {
        super.onResume()
        // Measured foreground state for status reporting (§ batteryStatus reports what it measured).
        AppState.activityVisible = true
    }

    override fun onPause() {
        AppState.activityVisible = false
        super.onPause()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Android 15 (API 35) enforces edge-to-edge for apps targeting 35, so the content
        // draws behind the status and navigation bars on every supported release here.
        // Opt in explicitly so API 33/34 look the same, then pad the app bar by hand.
        enableEdgeToEdge()
        handleIntent(intent)
        val store = (application as ContinuityApp).store
        setContent {
            MaterialTheme(
                colorScheme = darkColorScheme(
                    primary = Theme.accent,
                    onPrimary = Theme.accentOn,
                    background = Theme.base,
                    onBackground = Theme.text,
                    surface = Theme.surface0,
                    onSurface = Theme.text,
                    surfaceVariant = Theme.surface1,
                    onSurfaceVariant = Theme.subtext,
                    error = Theme.error
                )
            ) {
                Surface(color = MaterialTheme.colorScheme.background) {
                    ContinuityScreen(store)
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleIntent(intent)
    }

    private fun handleIntent(intent: Intent?) {
        if (intent == null) return
        when (intent.action) {
            Intent.ACTION_SEND -> {
                val uri = intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java)
                if (uri == null) {
                    AppState.note("shared item had no readable stream")
                } else {
                    AppState.pendingShares.value = PendingShare(listOf(uri))
                }
            }
            Intent.ACTION_SEND_MULTIPLE -> {
                val uris = intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM, Uri::class.java)
                    ?.filterNotNull().orEmpty()
                if (uris.isEmpty()) {
                    AppState.note("shared items had no readable streams")
                } else {
                    AppState.pendingShares.value = PendingShare(uris)
                }
            }
            Intent.ACTION_VIEW -> {
                val data = intent.data ?: return
                if (data.scheme == "continuity" && data.host == "pair") {
                    val target = DesktopTarget.fromParts(
                        data.getQueryParameter("host"),
                        data.getQueryParameter("port")?.toIntOrNull(),
                    )
                    val fingerprint = data.getQueryParameter("fpr")
                        ?: data.getQueryParameter("fp")
                    val validFingerprint = fingerprint == null ||
                        Regex("^[0-9a-fA-F]{64}$").matches(fingerprint)
                    if (target == null || !validFingerprint) {
                        AppState.note("invalid continuity pairing link")
                    } else {
                        // The link only prefills the target. Connecting still runs the full
                        // handshake and requires both devices to confirm the same SAS.
                        AppState.pendingPair.value = PairingLink(
                            target.host, target.port, fingerprint?.lowercase()
                        )
                    }
                }
            }
        }
    }

    fun startService(action: String? = null, host: String = "", port: Int = 0,
                     fingerprint: String? = null) {
        val intent = Intent(this, ContinuityService::class.java)
        if (action != null) intent.action = action
        if (host.isNotEmpty()) {
            intent.putExtra("host", host)
            intent.putExtra("port", port)
            intent.putExtra("fingerprint", fingerprint)
        }
        startForegroundService(intent)
    }

    fun startFileSend(uris: List<Uri>) {
        if (uris.isEmpty()) return
        val intent = Intent(this, ContinuityService::class.java).apply {
            action = ContinuityService.ACTION_SEND_FILES
            putStringArrayListExtra("uris", ArrayList(uris.map { it.toString() }))
        }
        startForegroundService(intent)
    }
}

@Composable
fun ContinuityScreen(store: Store) {
    val context = LocalContext.current
    val activity = context as? MainActivity
    val shizukuClipboard = (context.applicationContext as ContinuityApp).shizukuClipboard
    val status by AppState.status.collectAsStateWithLifecycle()
    val pairing by AppState.pairing.collectAsStateWithLifecycle()
    val notificationPermission = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        AppState.note(if (granted) "notifications enabled; service status will remain visible"
            else "notifications denied; enable them in system settings to see service status")
    }
    LaunchedEffect(Unit) {
        if (Build.VERSION.SDK_INT >= 33 &&
            context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) !=
                PackageManager.PERMISSION_GRANTED) {
            notificationPermission.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
    }
    val log by AppState.log.collectAsStateWithLifecycle()
    var tab by remember { mutableIntStateOf(0) }
    val tabs = listOf("Connection", "Share", "Phone", "Photos", "Sync", "Input",
        "Notes", "Privacy", "Diagnostics")
    val pendingShares by AppState.pendingShares.collectAsStateWithLifecycle()
    val pendingPair by AppState.pendingPair.collectAsStateWithLifecycle()
    val pendingCamera by AppState.pendingCamera.collectAsStateWithLifecycle()
    val transfer by AppState.transfer.collectAsStateWithLifecycle()
    val syncState by AppState.syncState.collectAsStateWithLifecycle()
    var cameraUri by remember { mutableStateOf<Uri?>(null) }
    var cameraFile by remember { mutableStateOf<File?>(null) }
    var contactsGranted by remember { mutableStateOf(store.contactsGranted) }
    val contactsPermission = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        store.refreshContactsPermission()
        contactsGranted = store.contactsGranted
        AppState.note(if (granted) "contacts permission granted; reconnect so the desktop can " +
            "see phone.contacts" else "contacts permission denied")
    }
    var callStateGranted by remember { mutableStateOf(store.callStatePermissionGranted) }
    var callStateEnabled by remember { mutableStateOf(store.callStateRelayEnabled) }
    val callStatePermission = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        store.refreshCallStatePermission()
        callStateGranted = store.callStatePermissionGranted
        callStateEnabled = granted && store.callStatePermissionGranted
        store.callStateRelayEnabled = callStateEnabled
        activity?.startService(ContinuityService.ACTION_REFRESH_CALL_STATE)
        AppState.note(if (callStateEnabled)
            "call-state relay enabled; reconnect so the desktop receives the new capability"
            else "call-state permission denied; call events remain disabled")
    }
    val setCallStateRelay: (Boolean) -> Unit = { enabled ->
        if (enabled) {
            store.refreshCallStatePermission()
            if (store.callStatePermissionGranted) {
                store.callStateRelayEnabled = true
                callStateEnabled = true
                callStateGranted = true
                activity?.startService(ContinuityService.ACTION_REFRESH_CALL_STATE)
                AppState.note("call-state relay enabled; reconnect so the desktop receives the new capability")
            } else {
                callStatePermission.launch(Manifest.permission.READ_PHONE_STATE)
            }
        } else {
            store.callStateRelayEnabled = false
            callStateEnabled = false
            activity?.startService(ContinuityService.ACTION_REFRESH_CALL_STATE)
            AppState.note("call-state relay disabled")
        }
    }
    val photoPicker = rememberLauncherForActivityResult(
        ActivityResultContracts.PickVisualMedia()
    ) { uri ->
        if (uri != null) activity?.startFileSend(listOf(uri))
        else AppState.note("photo selection cancelled")
    }
    var scanPages by remember { mutableStateOf<List<File>>(emptyList()) }
    var scanFile by remember { mutableStateOf<File?>(null) }
    val scanLauncher = rememberLauncherForActivityResult(ActivityResultContracts.TakePicture()) { ok ->
        val file = scanFile
        scanFile = null
        if (ok && file != null) {
            val next = ScanPolicy.add(
                scanPages.map { ScanPolicy.Page(it.absolutePath, it.lastModified()) },
                ScanPolicy.Page(file.absolutePath, System.currentTimeMillis()),
            )
            if (next == null) {
                file.delete()
                AppState.note("scan page limit reached (${ScanPolicy.MAX_PAGES})")
            } else {
                scanPages = next.map { File(it.path) }
            }
        } else {
            file?.delete()
        }
    }
    val treePicker = rememberLauncherForActivityResult(
        ActivityResultContracts.OpenDocumentTree()
    ) { uri ->
        if (uri == null) {
            AppState.note("folder selection cancelled")
        } else {
            val flags = Intent.FLAG_GRANT_READ_URI_PERMISSION or
                Intent.FLAG_GRANT_WRITE_URI_PERMISSION
            val persisted = runCatching {
                context.contentResolver.takePersistableUriPermission(uri, flags)
            }.isSuccess
            if (!persisted) {
                AppState.note("the folder grant could not be persisted")
            } else {
                store.syncRootUri = uri.toString()
                store.syncRootName = DocumentFile.fromTreeUri(context, uri)?.name
                    ?: "selected folder"
                AppState.note("sync folder selected: ${store.syncRootName}")
            }
        }
    }
    val cameraLauncher = rememberLauncherForActivityResult(ActivityResultContracts.TakePicture()) { ok ->
        val request = pendingCamera
        val uri = cameraUri
        val file = cameraFile
        if (request != null) {
            if (ok && uri != null) {
                ContinuityService.current?.completeCamera(request.requestId, uri)
            } else {
                file?.delete()
                ContinuityService.current?.cancelCamera(request.requestId)
            }
        }
        AppState.pendingCamera.value = null
        cameraUri = null
        cameraFile = null
    }

    Scaffold(
        containerColor = Theme.base,
        topBar = {
            Column(Modifier.windowInsetsPadding(WindowInsets.statusBars)) {
                Text(
                    "Continuity",
                    color = Theme.text,
                    fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.padding(start = 20.dp, top = 20.dp, bottom = 4.dp)
                )
                Text(
                    "Local-only pairing · no cloud account · no telemetry",
                    color = Theme.subtext,
                    modifier = Modifier.padding(start = 20.dp, bottom = 12.dp)
                )
                ScrollableTabRow(selectedTabIndex = tab, containerColor = Theme.mantle,
                    edgePadding = 8.dp) {
                    tabs.forEachIndexed { index, title ->
                        Tab(
                            selected = tab == index,
                            onClick = { tab = index },
                            text = { Text(title, color = if (tab == index) Theme.accent else Theme.subtext) }
                        )
                    }
                }
            }
        }
    ) { padding ->
        Column(
            Modifier
                .fillMaxSize()
                .padding(padding)
                .verticalScroll(rememberScrollState())
                .padding(16.dp),
                        verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            pendingShares?.let { share ->
                PendingShareCard(
                    share = share,
                    status = status,
                    onSend = { uris ->
                        AppState.pendingShares.value = null
                        activity?.startFileSend(uris)
                    },
                    onCancel = { AppState.pendingShares.value = null },
                )
            }
            pendingCamera?.let { request ->
                CameraRequestCard(
                    request = request,
                    onCapture = {
                        val file = File(File(context.cacheDir, "camera").apply { mkdirs() },
                            "${request.requestId}.jpg")
                        val uri = FileProvider.getUriForFile(
                            context, "${context.packageName}.files", file)
                        cameraFile = file
                        cameraUri = uri
                        cameraLauncher.launch(uri)
                    },
                    onCancel = {
                        AppState.pendingCamera.value = null
                        ContinuityService.current?.cancelCamera(request.requestId)
                    },
                )
            }
            pendingPair?.let { link ->
                PairingLinkCard(
                    link = link,
                    onConnect = {
                        AppState.pendingPair.value = null
                        activity?.startService(
                            ContinuityService.ACTION_CONNECT, link.host, link.port,
                            link.fingerprint,
                        )
                    },
                    onCancel = { AppState.pendingPair.value = null },
                )
            }

            when (tab) {
                0 -> ConnectionTab(status, pairing, store) { action, host, port, fingerprint ->
                    activity?.startService(action, host, port, fingerprint)
                }
                1 -> ShareTab(
                    status = status,
                    transfer = transfer,
                    onPushClipboard = {
                        activity?.startService(ContinuityService.ACTION_PUSH_CLIPBOARD)
                    },
                    onPickPhoto = {
                        photoPicker.launch(
                            androidx.activity.result.PickVisualMediaRequest(
                                ActivityResultContracts.PickVisualMedia.ImageOnly))
                    },
                    onCancelTransfer = {
                        activity?.startService(ContinuityService.ACTION_CANCEL_TRANSFERS)
                    },
                )
                2 -> PhoneTab(
                    contactsGranted = contactsGranted,
                    callStateGranted = callStateGranted,
                    callStateEnabled = callStateEnabled,
                    onRequestContacts = {
                        contactsPermission.launch(Manifest.permission.READ_CONTACTS)
                    },
                    onCallStateRelayChanged = setCallStateRelay,
                )
                3 -> PhotosTab(
                    status = status,
                    activity = activity,
                    scanPages = scanPages,
                    onAddPage = {
                        val file = ScanStore.newPageFile(context)
                        scanFile = file
                        scanLauncher.launch(FileProvider.getUriForFile(
                            context, "${context.packageName}.files", file))
                    },
                    onMovePage = { from, to ->
                        scanPages = ScanPolicy.move(
                            scanPages.map { ScanPolicy.Page(it.absolutePath, it.lastModified()) },
                            from, to,
                        ).map { File(it.path) }
                    },
                    onRemovePage = { index ->
                        scanPages.getOrNull(index)?.delete()
                        scanPages = scanPages.filterIndexed { i, _ -> i != index }
                    },
                    onClearPages = {
                        scanPages.forEach { it.delete() }
                        scanPages = emptyList()
                    },
                )
                4 -> SyncTab(
                    status = status,
                    store = store,
                    syncState = syncState,
                    onChooseFolder = { treePicker.launch(null) },
                    onSyncNow = { activity?.startService(ContinuityService.ACTION_SYNC_NOW) },
                )
                5 -> InputTab(status, store, activity)
                6 -> NotesTab(store)
                7 -> PrivacyTab(
                    store = store,
                    shizukuClipboard = shizukuClipboard,
                    onOpenDndSettings = {
                        context.startActivity(Intent(Settings.ACTION_NOTIFICATION_POLICY_ACCESS_SETTINGS))
                    },
                    onOpenShizuku = {
                        val launch = context.packageManager.getLaunchIntentForPackage(
                            "moe.shizuku.privileged.api")
                        if (launch != null) context.startActivity(launch)
                        else context.startActivity(Intent(
                            Intent.ACTION_VIEW, Uri.parse("https://shizuku.rikka.app/download/")))
                    },
                )
                else -> DiagnosticsTab(status, log)
            }
        }
    }
}

@Composable
private fun PhoneTab(
    contactsGranted: Boolean,
    callStateGranted: Boolean,
    callStateEnabled: Boolean,
    onRequestContacts: () -> Unit,
    onCallStateRelayChanged: (Boolean) -> Unit,
) {
    InfoCard("Calls and messages from your computer") {
        Text(
            "A paired desktop can ask this phone to open the system dialer with a number, or " +
                "the SMS composer with a short message. Nothing is called or sent silently: " +
                "you confirm in the system app.",
            color = Theme.subtext,
        )
        Text(
            "No CALL_PHONE, SEND_SMS or default-dialer/SMS role is requested. Continuity does " +
                "not read the call log, SMS database or caller ID.",
            color = Theme.subtext,
            style = MaterialTheme.typography.bodySmall,
        )
        Text(
            if (contactsGranted)
                "Contact lookup: granted. It returns at most ten name/number pairs for the " +
                    "exact query you type on the computer."
            else "Contact lookup: not granted. Dial and SMS handoff still work without it.",
            color = if (contactsGranted) Theme.ok else Theme.warn,
        )
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = onRequestContacts, enabled = !contactsGranted) {
                Text(if (contactsGranted) "Contacts allowed" else "Allow contact lookup")
            }
        }
        Text(
            "After a contacts permission change, reconnect so the desktop capability matches " +
                "the phone's real permission state.",
            color = Theme.subtext,
            style = MaterialTheme.typography.bodySmall,
        )
    }

    InfoCard("Incoming and ongoing mobile-call events") {
        Text(
            if (callStateEnabled && callStateGranted)
                "Call-state relay is enabled. Your paired computer receives only idle, ringing " +
                    "or off-hook state changes while Continuity is running."
            else "Call-state relay is off. It requires an explicit READ_PHONE_STATE permission " +
                "and does not start until you enable it.",
            color = if (callStateEnabled && callStateGranted) Theme.ok else Theme.warn,
        )
        Text(
            "No caller number, contact identity, call recording, call log or SMS content is " +
                "collected. The recent list contains only events observed while this service " +
                "was running; it is not your phone's historical call log.",
            color = Theme.subtext,
            style = MaterialTheme.typography.bodySmall,
        )
        Button(onClick = {
            onCallStateRelayChanged(!(callStateEnabled && callStateGranted))
        }) {
            Text(
                if (callStateEnabled && callStateGranted) "Disable call-state relay"
                else if (callStateGranted) "Enable call-state relay"
                else "Grant permission and enable call events"
            )
        }
    }
}

@Composable
private fun CameraRequestCard(request: CameraCaptureRequest, onCapture: () -> Unit,
                              onCancel: () -> Unit) {
    InfoCard("Camera request from your computer") {
        Text(
            if (request.mode == "scan")
                "The desktop asked for a document scan. This build opens the system camera "
                    + "for one page; automatic edge detection/cropping is not available."
            else "The desktop asked for a photo. Nothing is captured until you tap below and "
                + "confirm in the camera app.",
            color = Theme.subtext,
        )
        Text(
            "The image returns over the paired, encrypted session after you confirm; the "
                + "desktop still chooses where to save it.",
            color = Theme.subtext,
            style = MaterialTheme.typography.bodySmall,
        )
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = onCapture) { Text(if (request.mode == "scan") "Open camera" else "Take photo") }
            Button(onClick = onCancel) { Text("Cancel") }
        }
    }
}

@Composable
private fun PendingShareCard(share: PendingShare, status: JSONObject,
                             onSend: (List<Uri>) -> Unit, onCancel: () -> Unit) {
    val desktop = status.optJSONObject("desktop")
    val destination = desktop?.optString("name")?.takeIf { it.isNotBlank() }
    InfoCard("Share to your computer") {
        Text(
            if (share.uris.size == 1) "1 file selected" else "${share.uris.size} files selected",
            color = Theme.text,
        )
        Text(
            share.uris.take(3).joinToString("\n") { it.lastPathSegment ?: "file" },
            color = Theme.subtext,
            style = MaterialTheme.typography.bodySmall,
        )
        Text(
            destination?.let { "Destination: $it" } ?: "No desktop connected — pair one first.",
            color = if (destination != null) Theme.ok else Theme.warn,
            style = MaterialTheme.typography.bodySmall,
        )
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = { onSend(share.uris) }, enabled = destination != null) {
                Text("Send")
            }
            Button(onClick = onCancel) { Text("Cancel") }
        }
    }
}

@Composable
private fun PairingLinkCard(link: PairingLink, onConnect: () -> Unit, onCancel: () -> Unit) {
    InfoCard("Pairing link") {
        Text("${link.host}:${link.port}", color = Theme.text)
        Text(
            link.fingerprint?.let { "Pinned: ${it.take(16)}…" }
                ?: "No fingerprint in the link; both devices still show a code to compare.",
            color = Theme.subtext,
            style = MaterialTheme.typography.bodySmall,
        )
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = onConnect) { Text("Connect and verify code") }
            Button(onClick = onCancel) { Text("Cancel") }
        }
    }
}

@Composable
private fun ConnectionTab(status: JSONObject, pairing: JSONObject?, store: Store,
                          onStart: (String?, String, Int, String?) -> Unit) {
    var host by remember { mutableStateOf(store.lastDesktopHost ?: "") }
    var port by remember {
        mutableStateOf(store.lastDesktopPort?.toString() ?: "47820")
    }
    var fingerprint by remember { mutableStateOf(store.expectedFingerprint() ?: "") }
    val device = status.optJSONObject("device")
    val desktop = status.optJSONObject("desktop")

    InfoCard("This phone") {
        Text(device?.optString("name", "Continuity") ?: "Continuity", color = Theme.text)
        Text("fingerprint", color = Theme.subtext)
        Text(
            device?.optString("fingerprint", "").orEmpty(),
            color = Theme.subtext,
            style = MaterialTheme.typography.bodySmall
        )
        Text(
            if (status.optBoolean("running")) "Listening on port ${status.optInt("port")}"
            else "Service not running",
            color = if (status.optBoolean("running")) Theme.ok else Theme.warn
        )
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = { onStart(null, "", 0, null) }) { Text("Start service") }
            Button(onClick = { onStart(ContinuityService.ACTION_STOP, "", 0, null) }) { Text("Stop") }
        }
    }

    InfoCard("Connect to your computer") {
        OutlinedTextField(value = host, onValueChange = { host = it },
            label = { Text("Host / IP") }, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(value = port, onValueChange = { port = it.filter(Char::isDigit) },
            label = { Text("Port") }, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(value = fingerprint, onValueChange = { fingerprint = it },
            label = { Text("Pinned fingerprint (optional but recommended)") },
            modifier = Modifier.fillMaxWidth())
        Button(onClick = {
            onStart(ContinuityService.ACTION_CONNECT, host, port.toIntOrNull() ?: 47820,
                fingerprint.ifBlank { null })
        }) { Text("Connect") }
        Text(
            "The desktop shows a QR/deep link and a short code. Both devices must show the same "
                + "6 digits and 4 symbols before either side trusts the other.",
            color = Theme.subtext,
            style = MaterialTheme.typography.bodySmall
        )
    }

    if (pairing != null) {
        InfoCard("Confirm pairing") {
            val sas = pairing.optJSONObject("sas")
            Text(pairing.optString("name", "Unknown device"), color = Theme.text)
            Text(
                sas?.optString("digits", "------") ?: "------",
                color = Theme.accent,
                style = MaterialTheme.typography.headlineMedium
            )
            val emoji = sas?.optJSONArray("emoji")
            Text(
                (0 until (emoji?.length() ?: 0)).joinToString(" ") {
                    emoji?.optString(it) ?: ""
                },
                style = MaterialTheme.typography.headlineMedium
            )
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = { ContinuityService.current?.answerPairing(true) }) {
                    Text("They match")
                }
                Button(onClick = { ContinuityService.current?.answerPairing(false) }) {
                    Text("Reject")
                }
            }
        }
    }

    InfoCard("Session") {
        Text(
            desktop?.let { "Connected to ${it.optString("name")} (${it.optString("fingerprint").take(16)}…)" }
                ?: "No desktop connected",
            color = if (desktop != null) Theme.ok else Theme.subtext
        )
        Text("${status.optInt("sessions")} session(s)", color = Theme.subtext)
    }
}

@Composable
private fun ShareTab(status: JSONObject, transfer: TransferProgress?,
                     onPushClipboard: () -> Unit, onPickPhoto: () -> Unit,
                     onCancelTransfer: () -> Unit) {
    val context = LocalContext.current
    InfoCard("Send from this phone") {
        Text(
            "Use the Android share sheet with any file — Continuity appears as a share target. "
                + "Clipboard reads only ever happen when you press this button (Android 15 blocks "
                + "background clipboard access). When image clipboard is enabled, a copied "
                + "PNG/JPEG/WebP is sent through the same verified transfer path.",
            color = Theme.subtext
        )
        Button(onClick = onPushClipboard) { Text("Push clipboard to desktop") }
        Button(onClick = onPickPhoto) { Text("Send a photo (system picker)") }
        Button(onClick = {
            val tether = Intent("android.settings.TETHER_SETTINGS")
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            runCatching { context.startActivity(tether) }.onFailure {
                // OEMs that do not expose the tether screen still get a real, user-controlled
                // network settings page; this app never toggles tethering itself.
                context.startActivity(
                    Intent(Settings.ACTION_WIRELESS_SETTINGS)
                        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            }
        }) { Text("Open hotspot / tethering settings") }
        Button(onClick = {
            context.startActivity(
                Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            )
        }) { Text("Notification access settings") }
    }
    transfer?.let { item ->
        InfoCard("Transfer") {
            Text(item.name, color = Theme.text)
            val percent = if (item.total > 0) (item.sent * 100 / item.total).toInt() else 0
            Text(
                when {
                    item.active -> "$percent% · ${item.sent} of ${item.total} bytes"
                    item.failed -> "Failed"
                    else -> "Complete · ${item.total} bytes"
                },
                color = if (item.failed) Theme.error else Theme.subtext,
            )
            if (item.active) {
                Button(onClick = onCancelTransfer) { Text("Cancel transfer") }
            }
        }
    }
    InfoCard("Receiving") {
        Text(
            "Files arrive in this app's Downloads/Continuity folder after SHA-256 verification. "
                + "Links from the desktop always ask before opening.",
            color = Theme.subtext
        )
    }
}

@Composable
private fun PrivacyTab(
    store: Store,
    shizukuClipboard: ShizukuClipboardBridge,
    onOpenDndSettings: () -> Unit,
    onOpenShizuku: () -> Unit,
) {
    val context = LocalContext.current
    val shizukuStatus by shizukuClipboard.state.collectAsStateWithLifecycle()
    val powerManager = remember(context) {
        context.getSystemService(PowerManager::class.java)
    }
    var batteryExempt by remember {
        mutableStateOf(powerManager?.isIgnoringBatteryOptimizations(context.packageName) == true)
    }
    var clipboard by remember { mutableStateOf(store.clipboardEnabled) }
    var shizukuClipboardEnabled by remember { mutableStateOf(store.shizukuClipboardEnabled) }
    var dndRemote by remember { mutableStateOf(store.dndRemoteEnabled) }
    var dndCheck by remember { mutableIntStateOf(0) }
    val dndAccess = remember(dndCheck) { store.dndAccessGranted() }
    var clipboardImages by remember { mutableStateOf(store.clipboardImages) }
    var notifications by remember { mutableStateOf(store.notificationsEnabled) }
    var sensitive by remember { mutableStateOf(store.notificationsIncludeSensitive) }
    var otpHandoff by remember { mutableStateOf(store.verificationCodeHandoff) }
    var media by remember { mutableStateOf(store.mediaEnabled) }
    var privacy by remember { mutableStateOf(store.privacyMode) }

    InfoCard("Background reliability") {
        Text(
            if (batteryExempt) "Android battery optimizations: exempt"
            else "Android battery optimizations: active",
            color = if (batteryExempt) Theme.ok else Theme.warn,
            style = MaterialTheme.typography.bodyMedium,
        )
        Text(
            "This checks Android's power allowlist only. It does not detect Xiaomi/HyperOS " +
                "Background autostart or OEM battery management.",
            color = Theme.subtext,
            style = MaterialTheme.typography.bodySmall,
        )
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = {
                runCatching {
                    context.startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
                }.onFailure {
                    context.startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                        Uri.parse("package:${context.packageName}")))
                }
            }) { Text("Battery optimization settings") }
            Button(onClick = {
                batteryExempt = powerManager?.isIgnoringBatteryOptimizations(context.packageName) == true
            }) { Text("Re-check") }
        }
        Text(
            "Xiaomi/HyperOS: Settings → Apps → Permissions → Background autostart → enable " +
                "Continuity; then Settings → Apps → Manage apps → Continuity → Battery saver → " +
                "No restrictions. Optionally lock Continuity in Recents. Menu names vary by ROM.",
            color = Theme.subtext,
            style = MaterialTheme.typography.bodySmall,
        )
        Button(onClick = {
            context.startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                Uri.parse("package:${context.packageName}")))
        }) { Text("Open Continuity app info") }
    }

    InfoCard("Sharing") {
        SwitchRow("Clipboard sync", clipboard) {
            clipboard = it; store.clipboardEnabled = it
        }
        SwitchRow("Shizuku background text reads (experimental)", shizukuClipboardEnabled) {
            shizukuClipboardEnabled = it
            store.shizukuClipboardEnabled = it
            shizukuClipboard.setEnabled(it)
        }
        Text(
            shizukuStatus.message,
            color = if (shizukuStatus.ready) Theme.ok else Theme.warn,
            style = MaterialTheme.typography.bodySmall,
        )
        Text(
            "Used only after you explicitly press Push clipboard. It reads text only: no clipboard " +
                "watcher, polling or automatic forwarding. The regular foreground clipboard path " +
                "remains the fallback.",
            color = Theme.subtext,
            style = MaterialTheme.typography.bodySmall,
        )
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = { shizukuClipboard.requestAccess() }, enabled = shizukuClipboardEnabled) {
                Text("Request / refresh Shizuku access")
            }
            Button(onClick = onOpenShizuku) { Text("Open Shizuku") }
        }
        SwitchRow("Image clipboard (PNG/JPEG/WebP, 8 MiB)", clipboardImages) {
            clipboardImages = it; store.clipboardImages = it
        }
        SwitchRow("Mirror notifications", notifications) {
            notifications = it; store.notificationsEnabled = it
        }
        SwitchRow("Include sensitive notifications", sensitive) {
            sensitive = it; store.notificationsIncludeSensitive = it
        }
        SwitchRow("Verification-code handoff (code only)", otpHandoff) {
            otpHandoff = it; store.verificationCodeHandoff = it
        }
        SwitchRow("Media controls (now playing)", media) {
            media = it; store.mediaEnabled = it
            // Turning it back on re-reads the real session; off is enforced in MediaRelay's
            // publish/command path, so stale state is never sent.
            if (it) ContinuityService.current?.let { service -> MediaRelay.attach(service) }
        }
        SwitchRow("Privacy mode (pause everything)", privacy) {
            privacy = it
            store.privacyMode = it
            // Stop read-only telephony callbacks immediately when the global privacy pause starts.
            if (ContinuityService.current != null) {
                context.startService(
                    Intent(context, ContinuityService::class.java)
                        .setAction(ContinuityService.ACTION_REFRESH_CALL_STATE)
                )
            }
        }
        SwitchRow("Allow the computer to set phone Do Not Disturb", dndRemote) {
            dndRemote = it
            store.dndRemoteEnabled = it
            if (it && !store.dndAccessGranted()) onOpenDndSettings()
        }
        Text(
            if (dndAccess)
                "Do Not Disturb policy access: granted. The phone applies the change and keeps "
                    + "the restore timer; the desktop never holds the state."
            else "Do Not Disturb policy access: not granted. Turn it on in the system settings "
                + "below, then re-check. Dial/SMS handoff does not need it.",
            color = if (dndAccess) Theme.ok else Theme.warn,
            style = MaterialTheme.typography.bodySmall,
        )
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = onOpenDndSettings) { Text("Open DND access settings") }
            Button(onClick = { dndCheck++ }) { Text("Re-check access") }
        }
        Text(
            "Android 15 redacts sensitive notifications unless you explicitly grant the "
                + "RECEIVE_SENSITIVE_NOTIFICATIONS app-op. Continuity never runs that command for "
                + "you; it is an opt-in you apply yourself.",
            color = Theme.subtext,
            style = MaterialTheme.typography.bodySmall
        )
    }
}

@Composable
private fun PhotosTab(
    status: JSONObject,
    activity: MainActivity?,
    scanPages: List<File>,
    onAddPage: () -> Unit,
    onMovePage: (Int, Int) -> Unit,
    onRemovePage: (Int) -> Unit,
    onClearPages: () -> Unit,
) {
    val context = LocalContext.current
    var granted by remember { mutableStateOf(PhotoShelf.permissionGranted(context)) }
    var photos by remember { mutableStateOf<List<PhotoShelf.Photo>>(emptyList()) }
    var selected by remember { mutableStateOf<Set<String>>(emptySet()) }
    val permissions = if (Build.VERSION.SDK_INT >= 34) arrayOf(
        Manifest.permission.READ_MEDIA_IMAGES,
        Manifest.permission.READ_MEDIA_VISUAL_USER_SELECTED,
    ) else arrayOf(Manifest.permission.READ_MEDIA_IMAGES)
    val permissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { result ->
        granted = PhotoShelf.permissionGranted(context)
        AppState.note(if (granted) "photo access granted: " +
            (if (result[Manifest.permission.READ_MEDIA_IMAGES] == true) "library" else "selected")
        else "photo access denied; system picker remains available")
    }
    val picker = rememberLauncherForActivityResult(
        ActivityResultContracts.PickVisualMedia()
    ) { uri -> if (uri != null) activity?.startFileSend(listOf(uri)) }
    LaunchedEffect(granted) {
        if (granted) photos = withContext(Dispatchers.IO) { PhotoShelf.query(context, 40) }
    }
    InfoCard("Recent photos") {
        Text(
            "The shelf reads only scoped photo metadata, never the whole gallery automatically. "
                + "Android 14+ may grant selected photos only. Nothing leaves the phone until "
                + "you select it and press Send.",
            color = Theme.subtext
        )
        Text(
            if (granted) "${photos.size} recent photo(s) visible"
            else "Photo access is not granted. The system picker still works.",
            color = if (granted) Theme.ok else Theme.warn
        )
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = { permissionLauncher.launch(permissions) }, enabled = !granted) {
                Text("Allow photo access")
            }
            Button(onClick = {
                picker.launch(androidx.activity.result.PickVisualMediaRequest(
                    ActivityResultContracts.PickVisualMedia.ImageOnly))
            }) { Text("System picker") }
            Button(
                enabled = selected.isNotEmpty(),
                onClick = {
                    val uris = photos.filter { it.id in selected }.map { it.uri }
                    selected = emptySet()
                    activity?.startFileSend(uris)
                }
            ) { Text("Send selected (${selected.size})") }
        }
        photos.forEach { photo ->
            var bitmap by remember(photo.id) { mutableStateOf<Bitmap?>(null) }
            LaunchedEffect(photo.id) {
                bitmap = withContext(Dispatchers.IO) {
                    runCatching {
                        context.contentResolver.loadThumbnail(photo.uri, Size(96, 96), null)
                    }.getOrNull()
                }
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                bitmap?.let {
                    Image(it.asImageBitmap(), contentDescription = photo.name,
                        modifier = Modifier.size(64.dp), contentScale = ContentScale.Crop)
                }
                Column(Modifier.padding(start = 8.dp)) {
                    Text(photo.name, color = Theme.text)
                    Text("${photo.mime} · ${photo.size} bytes", color = Theme.subtext)
                }
                Button(onClick = {
                    selected = if (photo.id in selected) selected - photo.id else selected + photo.id
                }) { Text(if (photo.id in selected) "Selected" else "Select") }
            }
        }
        if (granted && photos.isEmpty()) {
            Text("No visible photos. Use the system picker for a one-off send.", color = Theme.subtext)
        }
    }
    ScanCard(
        pages = scanPages,
        activity = activity,
        onAddPage = onAddPage,
        onMovePage = onMovePage,
        onRemovePage = onRemovePage,
        onClearPages = onClearPages,
    )
    InfoCard("Desktop state") {
        val desktop = status.optJSONObject("desktop")
        Text(desktop?.optString("name") ?: "No desktop connected",
            color = if (desktop != null) Theme.ok else Theme.subtext)
    }
}

@Composable
private fun ScanCard(
    pages: List<File>,
    activity: MainActivity?,
    onAddPage: () -> Unit,
    onMovePage: (Int, Int) -> Unit,
    onRemovePage: (Int) -> Unit,
    onClearPages: () -> Unit,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var busy by remember { mutableStateOf(false) }
    fun savePdf(alsoSend: Boolean) {
        if (pages.isEmpty() || busy) return
        busy = true
        scope.launch {
            val uri = withContext(Dispatchers.IO) {
                ScanStore.writePdf(context, pages, ScanPolicy.pdfName(System.currentTimeMillis()))
            }
            busy = false
            if (uri == null) {
                AppState.note("PDF export failed")
            } else {
                AppState.note("scan saved to Downloads (${pages.size} page(s))")
                if (alsoSend) activity?.startFileSend(listOf(uri))
            }
        }
    }
    InfoCard("Scan pages into a PDF") {
        Text(
            "Capture one page at a time with the system camera. Order and remove pages here, "
                + "then save one PDF to Downloads or send it to the paired computer. "
                + "Edge detection and perspective correction are not applied in this build.",
            color = Theme.subtext,
        )
        Text(
            if (pages.isEmpty()) "No pages yet"
            else "${pages.size} page(s), in this order",
            color = if (pages.isEmpty()) Theme.subtext else Theme.ok,
        )
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = onAddPage, enabled = pages.size < ScanPolicy.MAX_PAGES) {
                Text(if (pages.isEmpty()) "Add page" else "Add page (${pages.size + 1})")
            }
            Button(onClick = { savePdf(false) }, enabled = pages.isNotEmpty() && !busy) {
                Text(if (busy) "Working..." else "Save PDF")
            }
            Button(onClick = { savePdf(true) }, enabled = pages.isNotEmpty() && !busy) {
                Text("Send PDF")
            }
            Button(onClick = onClearPages, enabled = pages.isNotEmpty() && !busy) {
                Text("Clear")
            }
        }
        pages.forEachIndexed { index, file ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Page ${index + 1}", color = Theme.text)
                    Text("${file.name} - ${file.length()} bytes", color = Theme.subtext,
                        style = MaterialTheme.typography.bodySmall)
                }
                Button(onClick = { onMovePage(index, index - 1) }, enabled = index > 0) {
                    Text("Up")
                }
                Button(
                    onClick = { onMovePage(index, index + 1) },
                    enabled = index < pages.lastIndex,
                ) { Text("Down") }
                Button(onClick = { onRemovePage(index) }) { Text("Remove") }
            }
        }
    }
}

@Composable
private fun SyncTab(
    status: JSONObject,
    store: Store,
    syncState: SyncState,
    onChooseFolder: () -> Unit,
    onSyncNow: () -> Unit,
) {
    var enabled by remember { mutableStateOf(store.syncEnabled) }
    val desktop = status.optJSONObject("desktop")
    val caps = desktop?.optJSONArray("caps")
    val desktopSupports = (0 until (caps?.length() ?: 0)).any {
        caps?.optString(it) == "sync.folders"
    }
    InfoCard("Folder sync") {
        Text(
            "Pick one phone folder. The paired computer plans every change and shows you a "
                + "preview before anything moves. Both directions are supported. The computer "
                + "keeps its own deletions in a recoverable trash; a deletion this app applies "
                + "to the selected folder is permanent.",
            color = Theme.subtext,
        )
        Row(verticalAlignment = Alignment.CenterVertically) {
            Switch(checked = enabled, onCheckedChange = {
                enabled = it
                store.syncEnabled = it
                AppState.note(if (it) "folder sync enabled; reconnect so the computer sees it"
                else "folder sync disabled")
            })
            Text(
                if (enabled) "Folder sync is on" else "Folder sync is off",
                color = if (enabled) Theme.ok else Theme.subtext,
                modifier = Modifier.padding(start = 8.dp),
            )
        }
        Text(
            if (store.syncRootUri.isEmpty()) "No phone folder selected"
            else "Folder: ${store.syncRootName.ifEmpty { "selected" }}",
            color = if (store.syncRootUri.isEmpty()) Theme.warn else Theme.text,
        )
        Text(
            when {
                desktop == null -> "No computer connected"
                desktopSupports -> "Connected computer: folder sync is available"
                else -> "The computer has no approved sync folder yet"
            },
            color = if (desktopSupports) Theme.ok else Theme.warn,
            style = MaterialTheme.typography.bodySmall,
        )
        Text(
            if (syncState.running) "Sync running" else "Last result: ${syncState.summary}",
            color = if (syncState.running) Theme.accent else Theme.subtext,
        )
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = onChooseFolder) { Text("Choose folder") }
            Button(
                onClick = onSyncNow,
                enabled = enabled && store.syncRootUri.isNotEmpty() &&
                    desktopSupports && !syncState.running,
            ) { Text(if (syncState.running) "Syncing..." else "Sync now") }
        }
        Text(
            "Limits: 3,000 files per folder, 2 GiB per file, 64 KiB chunks. A folder "
                + "over a limit fails clearly instead of being partly synced.",
            color = Theme.subtext,
            style = MaterialTheme.typography.bodySmall,
        )
    }
}

@Composable
private fun InputTab(status: JSONObject, store: Store, activity: MainActivity?) {
    var enabled by remember { mutableStateOf(store.remoteInputEnabled) }
    var text by remember { mutableStateOf("") }
    val desktop = status.optJSONObject("desktop")
    val caps = desktop?.optJSONArray("caps")
    fun hasCap(name: String): Boolean =
        (0 until (caps?.length() ?: 0)).any { caps?.optString(it) == name }
    val touchpad = hasCap("input.touchpad")
    val presenter = hasCap("presenter.control")
    InfoCard("Remote input") {
        Text(
            "This sends small pointer and keyboard events to the paired desktop. It is off by "
                + "default. The desktop also needs ydotool/wtype (or a permissioned uinput "
                + "device) and its own input switch enabled.",
            color = Theme.subtext
        )
        SwitchRow("Allow remote input from this phone", enabled) {
            enabled = it; store.remoteInputEnabled = it
        }
        Text(
            when {
                desktop == null -> "No paired desktop connected."
                !touchpad -> "Desktop did not advertise input.touchpad."
                !enabled -> "Remote input is off on this phone."
                else -> "Touchpad ready."
            },
            color = if (desktop != null && touchpad && enabled) Theme.ok else Theme.warn
        )
        Box(
            Modifier
                .fillMaxWidth()
                .height(240.dp)
                .background(Theme.surface1)
                .pointerInput(enabled, touchpad) {
                    detectTapGestures(
                        onTap = {
                            if (enabled && touchpad) ContinuityService.current?.sendPointer("click")
                        },
                        onDoubleTap = {
                            if (enabled && touchpad) {
                                ContinuityService.current?.sendPointer("double_click")
                            }
                        },
                        onLongPress = {
                            if (enabled && touchpad) {
                                ContinuityService.current?.sendPointer("right_click")
                            }
                        },
                    )
                }
                .pointerInput(enabled, touchpad) {
                    detectDragGestures { change, drag ->
                        change.consume()
                        if (enabled && touchpad) {
                            ContinuityService.current?.sendPointer(
                                "move", drag.x.toInt(), drag.y.toInt())
                        }
                    }
                }
        ) {
            Text("Touchpad: tap, double-tap, long-press, drag",
                color = Theme.subtext, modifier = Modifier.padding(12.dp))
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(enabled = enabled && touchpad,
                onClick = { ContinuityService.current?.sendPointer("scroll", dy = 120) }) {
                Text("Scroll down")
            }
            Button(enabled = enabled && touchpad,
                onClick = { ContinuityService.current?.sendPointer("scroll", dy = -120) }) {
                Text("Scroll up")
            }
            Button(enabled = enabled && touchpad,
                onClick = { ContinuityService.current?.sendPointer("right_click") }) {
                Text("Right click")
            }
        }
        OutlinedTextField(value = text, onValueChange = { text = it },
            label = { Text("Type on desktop") }, modifier = Modifier.fillMaxWidth())
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(enabled = enabled && touchpad && text.isNotBlank(), onClick = {
                ContinuityService.current?.sendText(text)
                text = ""
            }) { Text("Send text") }
            Button(enabled = enabled && touchpad,
                onClick = { ContinuityService.current?.sendKey("Return") }) { Text("Enter") }
            Button(enabled = enabled && touchpad,
                onClick = { ContinuityService.current?.sendKey("BackSpace") }) {
                Text("Backspace")
            }
        }
    }
    InfoCard("Presenter") {
        Text(
            if (presenter) "Allowlisted slide actions are available to the desktop."
            else "Desktop did not advertise presenter.control; no slide keys will be sent.",
            color = if (presenter) Theme.ok else Theme.warn
        )
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(enabled = enabled && presenter,
                onClick = { ContinuityService.current?.sendPresenter("previous") }) {
                Text("Previous")
            }
            Button(enabled = enabled && presenter,
                onClick = { ContinuityService.current?.sendPresenter("next") }) {
                Text("Next")
            }
            Button(enabled = enabled && presenter,
                onClick = { ContinuityService.current?.sendPresenter("start") }) {
                Text("Start")
            }
        }
        Text("Blank/unblank is not exposed because no supported presentation API is present.",
            color = Theme.subtext, style = MaterialTheme.typography.bodySmall)
    }
}

@Composable
private fun NotesTab(store: Store) {
    val context = LocalContext.current
    val notes = remember { NotesStore(context) }
    val version by AppState.notesVersion.collectAsStateWithLifecycle()
    var tick by remember { mutableIntStateOf(0) }
    var title by remember { mutableStateOf("") }
    var body by remember { mutableStateOf("") }
    var draftDueAt by remember { mutableStateOf<String?>(null) }
    var enabled by remember { mutableStateOf(store.notesEnabled) }
    val items = remember(version, tick) { notes.list() }
    fun changed() { tick++; AppState.notesVersion.value++ }
    fun chooseReminder(current: String? = null, onSelected: (String) -> Unit) {
        val zone = ZoneId.systemDefault()
        val today = LocalDate.now(zone)
        // Reminders fire at 09:00 local time; don't offer a date whose trigger already passed.
        val minimumDate = if (LocalTime.now(zone).isBefore(LocalTime.of(9, 0))) today
            else today.plusDays(1)
        val requested = runCatching { Instant.parse(current).atZone(zone).toLocalDate() }
            .getOrElse { minimumDate }
        val date = if (requested.isBefore(minimumDate)) minimumDate else requested
        val picker = DatePickerDialog(context, { _, year, month, day ->
            onSelected(LocalDate.of(year, month + 1, day).atTime(9, 0)
                .atZone(zone).toInstant().toString())
        }, date.year, date.monthValue - 1, date.dayOfMonth)
        picker.datePicker.minDate = minimumDate.atStartOfDay(zone).toInstant().toEpochMilli()
        picker.show()
    }
    fun dueLabel(value: String): String = runCatching {
        Instant.parse(value).atZone(ZoneId.systemDefault()).toLocalDate().toString()
    }.getOrDefault(value)
    InfoCard("Notes and to-dos") {
        Text(
            "Local-first: records stay on this phone and this paired desktop. There is no cloud "
                + "store. Deletes leave a tombstone and equal-revision edits keep both copies. "
                + "Optional reminders are scheduled locally for 09:00 on the selected date.",
            color = Theme.subtext
        )
        SwitchRow("Notes enabled", enabled) {
            enabled = it; store.notesEnabled = it
        }
        OutlinedTextField(value = title, onValueChange = { title = it.take(200) },
            label = { Text("Title") }, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(value = body, onValueChange = { body = it.take(20000) },
            label = { Text("Note / task") }, modifier = Modifier.fillMaxWidth())
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = { chooseReminder(draftDueAt) { draftDueAt = it } }) {
                Text(if (draftDueAt == null) "Set reminder date" else "Reminder: ${dueLabel(draftDueAt!!)}")
            }
            Button(enabled = draftDueAt != null, onClick = { draftDueAt = null }) {
                Text("Clear date")
            }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(enabled = enabled && (title.isNotBlank() || body.isNotBlank()), onClick = {
                runCatching { notes.create(title, body, draftDueAt) }
                    .onSuccess { title = ""; body = ""; draftDueAt = null; changed() }
                    .onFailure { AppState.note(it.message ?: "could not create note") }
            }) { Text("Add") }
            Button(enabled = enabled, onClick = {
                ContinuityService.current?.syncNotes()
                changed()
            }) { Text("Sync with desktop") }
        }
        if (items.isEmpty()) Text("No notes yet.", color = Theme.subtext)
        items.forEach { note ->
            val id = note.optString("id")
            val done = note.optBoolean("done")
            val dueAt = note.optString("due_at").takeIf { it.isNotBlank() && it != "null" }
            Card(colors = CardDefaults.cardColors(containerColor = Theme.surface1),
                modifier = Modifier.fillMaxWidth()) {
                Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(note.optString("title", "Untitled"), color = Theme.text,
                        fontWeight = FontWeight.SemiBold)
                    if (note.optString("body").isNotBlank()) {
                        Text(note.optString("body"), color = Theme.subtext)
                    }
                    Text(if (done) "Done" else "Open",
                        color = if (done) Theme.ok else Theme.warn)
                    if (dueAt != null) Text("Reminder: ${dueLabel(dueAt)}",
                        color = Theme.subtext)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(onClick = {
                            runCatching { notes.update(id, done = !done); changed() }
                                .onFailure { AppState.note(it.message ?: "could not update note") }
                        }) { Text(if (done) "Reopen" else "Complete") }
                        Button(onClick = {
                            chooseReminder(dueAt) { selected ->
                                runCatching {
                                    notes.update(id, dueAt = selected, updateDueAt = true); changed()
                                }.onFailure { AppState.note(it.message ?: "could not set reminder") }
                            }
                        }) { Text("Set date") }
                        Button(enabled = dueAt != null, onClick = {
                            runCatching {
                                notes.update(id, dueAt = null, updateDueAt = true); changed()
                            }.onFailure { AppState.note(it.message ?: "could not clear reminder") }
                        }) { Text("Clear date") }
                        Button(onClick = {
                            runCatching { notes.delete(id); changed() }
                                .onFailure { AppState.note(it.message ?: "could not delete note") }
                        }) { Text("Delete") }
                    }
                }
            }
        }
    }
}

@Composable
private fun DiagnosticsTab(status: JSONObject, log: List<String>) {
    InfoCard("Device") {
        Text("Android ${Build.VERSION.RELEASE} (API ${Build.VERSION.SDK_INT})", color = Theme.text)
        Text("${Build.MANUFACTURER} ${Build.MODEL}", color = Theme.subtext)
    }
    InfoCard("Capabilities") {
        Text("service running: ${status.optBoolean("running")}", color = Theme.subtext)
        Text("sessions: ${status.optInt("sessions")}", color = Theme.subtext)
        Text(
            "notification relay: ${if (NotificationRelay.active != null) "connected" else "not connected"}",
            color = Theme.subtext
        )
    }
    InfoCard("Log") {
        log.takeLast(20).forEach { Text("• $it", color = Theme.subtext) }
    }
}

@Composable
private fun InfoCard(title: String, content: @Composable () -> Unit) {
    Card(
        colors = CardDefaults.cardColors(containerColor = Theme.surface0),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(title, color = Theme.text, fontWeight = FontWeight.SemiBold)
            content()
        }
    }
}

@Composable
private fun SwitchRow(label: String, checked: Boolean, onChange: (Boolean) -> Unit) {
    Row(
        Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically
    ) {
        Text(label, color = Theme.text)
        Switch(checked = checked, onCheckedChange = onChange)
    }
}
