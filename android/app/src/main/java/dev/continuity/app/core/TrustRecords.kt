package dev.continuity.app.core

import org.json.JSONObject

/**
 * Pure operations on the phone's trust map (fingerprint -> profile).
 *
 * Kept separate from [Store] so the rules that matter for reconnect can be tested without an
 * Android Context: a revoked peer is never returned, an endpoint can only be remembered for an
 * already-trusted fingerprint, and more than one desktop can keep its own endpoint pin.
 */
internal object TrustRecords {
    fun isTrusted(all: JSONObject, fingerprint: String): Boolean =
        all.optJSONObject(fingerprint)?.optBoolean("revoked", false) == false

    fun isRevoked(all: JSONObject, fingerprint: String): Boolean =
        all.optJSONObject(fingerprint)?.optBoolean("revoked", false) ?: false

    fun put(
        all: JSONObject,
        fingerprint: String,
        name: String,
        deviceId: String,
        platform: String,
        sasDigits: String,
        now: String,
    ): JSONObject {
        all.put(
            fingerprint,
            JSONObject()
                .put("name", name.take(64))
                .put("device_id", deviceId.take(128))
                .put("platform", platform.take(32))
                .put("paired_at", now)
                .put("sas", sasDigits)
                .put("revoked", false)
        )
        return all
    }

    fun revoke(all: JSONObject, fingerprint: String, now: String): JSONObject {
        val entry = all.optJSONObject(fingerprint) ?: return all
        entry.put("revoked", true).put("revoked_at", now)
        all.put(fingerprint, entry)
        return all
    }

    fun rememberEndpoint(all: JSONObject, fingerprint: String, host: String, port: Int): JSONObject {
        val entry = all.optJSONObject(fingerprint) ?: return all
        entry.put("host", host.take(255)).put("port", port)
        all.put(fingerprint, entry)
        return all
    }

    /** Pin for a remembered endpoint; revoked entries are ignored. */
    fun fingerprintFor(all: JSONObject, host: String, port: Int): String? =
        all.keys().asSequence().firstOrNull { key ->
            val entry = all.optJSONObject(key) ?: return@firstOrNull false
            !entry.optBoolean("revoked", false) &&
                entry.optString("host").equals(host, ignoreCase = true) &&
                entry.optInt("port", 0) == port
        }

    fun trusted(all: JSONObject): List<JSONObject> =
        all.keys().asSequence().mapNotNull { key ->
            val entry = all.optJSONObject(key) ?: return@mapNotNull null
            if (entry.optBoolean("revoked", false)) null
            else entry.put("fingerprint", key)
        }.toList()
}
