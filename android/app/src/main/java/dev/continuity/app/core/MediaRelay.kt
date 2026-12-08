package dev.continuity.app.core

import android.content.ComponentName
import android.content.Context
import android.media.MediaMetadata
import android.media.session.MediaController
import android.media.session.MediaSessionManager
import android.media.session.PlaybackState
import android.os.Handler
import android.os.Looper
import org.json.JSONArray
import org.json.JSONObject

/**
 * Bridges the phone's real MediaSession to the paired desktop.
 *
 * Honesty rules:
 * - metadata and playback state come from the platform's active [MediaController]; nothing is
 *   invented when no session exists (`snapshot()` returns null and no state is sent);
 * - commands are restricted by [MediaBridge.normalize] and executed through TransportControls;
 * - the listener requires notification access, which the user grants explicitly; a missing grant
 *   is a caught SecurityException, not a crash and not a fake "connected" state;
 * - the desktop is only told what the active session publishes. Apps that publish no metadata
 *   simply show as playing/paused with their package name.
 */
object MediaRelay {
    private val handler = Handler(Looper.getMainLooper())
    private var manager: MediaSessionManager? = null
    private var component: ComponentName? = null
    private var controller: MediaController? = null
    private var service: ContinuityService? = null
    private var listener: MediaSessionManager.OnActiveSessionsChangedListener? = null

    private val callback = object : MediaController.Callback() {
        override fun onPlaybackStateChanged(state: PlaybackState?) = publish()
        override fun onMetadataChanged(metadata: MediaMetadata?) = publish()
        override fun onSessionDestroyed() = bind(null)
    }

    @Synchronized
    fun attach(service: ContinuityService) {
        this.service = service
        val sessions = service.getSystemService(Context.MEDIA_SESSION_SERVICE)
            as? MediaSessionManager ?: return
        val component = ComponentName(service, NotificationRelay::class.java)
        if (manager === sessions && this.component == component && listener != null) {
            publish()
            return
        }
        detachListener()
        this.manager = sessions
        this.component = component
        val activeListener =
            MediaSessionManager.OnActiveSessionsChangedListener { controllers ->
                bind(controllers?.firstOrNull())
            }
        try {
            sessions.addOnActiveSessionsChangedListener(activeListener, component, handler)
            listener = activeListener
            bind(sessions.getActiveSessions(component).firstOrNull())
        } catch (exc: SecurityException) {
            // Notification access has not been granted; media is unavailable until it is.
            AppState.note("media sessions unavailable: notification access not granted")
            bind(null)
        } catch (exc: Exception) {
            AppState.note("media sessions unavailable: ${exc.message}")
            bind(null)
        }
    }

    @Synchronized
    fun detach() {
        detachListener()
        service = null
    }

    /** Re-read the active session, e.g. after a trusted desktop connects. */
    fun refresh() = publish()

    private fun detachListener() {
        val oldListener = listener
        val oldManager = manager
        val oldComponent = component
        if (oldListener != null && oldManager != null && oldComponent != null) {
            runCatching {
                oldManager.removeOnActiveSessionsChangedListener(oldListener)
            }
        }
        listener = null
        manager = null
        component = null
        bind(null)
    }

    private fun bind(next: MediaController?) {
        if (controller === next) {
            publish()
            return
        }
        runCatching { controller?.unregisterCallback(callback) }
        controller = next
        runCatching { next?.registerCallback(callback, handler) }
        publish()
    }

    private fun publish() {
        val current = service ?: return
        // null is meaningful: the active session ended, notification access was lost, or the
        // controller was destroyed. The service turns it into an explicit media.clear.
        current.submitMediaState(snapshot())
    }

    /** The current session as a protocol-safe object, or null when nothing is active. */
    fun snapshot(): JSONObject? {
        val active = controller ?: return null
        val packageName = active.packageName ?: return null
        if (packageName.isBlank()) return null
        val metadata = active.metadata
        val playback = active.playbackState
        val actions = JSONArray()
        val mask = playback?.actions ?: 0L
        if (mask and PlaybackState.ACTION_PLAY != 0L) actions.put("play")
        if (mask and PlaybackState.ACTION_PAUSE != 0L) actions.put("pause")
        if (mask and PlaybackState.ACTION_PLAY_PAUSE != 0L) actions.put("play_pause")
        if (mask and PlaybackState.ACTION_SKIP_TO_NEXT != 0L) actions.put("next")
        if (mask and PlaybackState.ACTION_SKIP_TO_PREVIOUS != 0L) actions.put("previous")
        if (mask and PlaybackState.ACTION_STOP != 0L) actions.put("stop")
        return JSONObject()
            .put("app", MediaBridge.text(packageName, 64))
            .put("playing", playback?.state == PlaybackState.STATE_PLAYING)
            .put("title", MediaBridge.text(metadata?.getString(MediaMetadata.METADATA_KEY_TITLE)))
            .put("artist", MediaBridge.text(metadata?.getString(MediaMetadata.METADATA_KEY_ARTIST)))
            .put("album", MediaBridge.text(metadata?.getString(MediaMetadata.METADATA_KEY_ALBUM)))
            .put("duration_ms", MediaBridge.position(
                metadata?.getLong(MediaMetadata.METADATA_KEY_DURATION) ?: 0L))
            .put("position_ms", MediaBridge.position(playback?.position ?: 0L))
            .put("actions", actions)
    }

    /** Execute one allowlisted transport action. Returns false when nothing can handle it. */
    fun command(action: String?): Boolean {
        val normalized = MediaBridge.normalize(action) ?: return false
        val active = controller ?: return false
        val controls = active.transportControls ?: return false
        return try {
            when (normalized) {
                "play" -> controls.play()
                "pause" -> controls.pause()
                "play_pause" -> if (active.playbackState?.state == PlaybackState.STATE_PLAYING) {
                    controls.pause()
                } else {
                    controls.play()
                }
                "next" -> controls.skipToNext()
                "previous" -> controls.skipToPrevious()
                "stop" -> controls.stop()
            }
            true
        } catch (exc: Exception) {
            AppState.note("media command failed: ${exc.message}")
            false
        }
    }
}
