package dev.continuity.app.core

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class TrustRecordsTest {
    private val now = "2026-12-04T00:00:00Z"
    private val first = "a".repeat(64)
    private val second = "b".repeat(64)

    private fun trusted(vararg fingerprints: String): JSONObject {
        var all = JSONObject()
        fingerprints.forEach { fingerprint ->
            all = TrustRecords.put(all, fingerprint, "desktop-$fingerprint", "id-$fingerprint",
                "linux", "123456", now)
        }
        return all
    }

    @Test
    fun storedPeerIsTrustedUntilRevoked() {
        val all = trusted(first)
        assertTrue(TrustRecords.isTrusted(all, first))
        assertFalse(TrustRecords.isRevoked(all, first))
        TrustRecords.revoke(all, first, now)
        assertFalse(TrustRecords.isTrusted(all, first))
        assertTrue(TrustRecords.isRevoked(all, first))
        assertEquals(0, TrustRecords.trusted(all).size)
    }

    @Test
    fun eachTrustedDesktopKeepsItsOwnEndpointPin() {
        var all = trusted(first, second)
        all = TrustRecords.rememberEndpoint(all, first, "192.168.1.10", 47820)
        all = TrustRecords.rememberEndpoint(all, second, "192.168.1.11", 47820)
        assertEquals(first, TrustRecords.fingerprintFor(all, "192.168.1.10", 47820))
        assertEquals(second, TrustRecords.fingerprintFor(all, "192.168.1.11", 47820))
        assertNull(TrustRecords.fingerprintFor(all, "192.168.1.12", 47820))
        assertNull(TrustRecords.fingerprintFor(all, "192.168.1.10", 47821))
    }

    @Test
    fun revokedEndpointIsNeverUsedForReconnect() {
        var all = trusted(first)
        all = TrustRecords.rememberEndpoint(all, first, "desktop.local", 47820)
        TrustRecords.revoke(all, first, now)
        assertNull(TrustRecords.fingerprintFor(all, "desktop.local", 47820))
    }

    @Test
    fun endpointCannotBeAttachedToAnUnknownFingerprint() {
        val all = JSONObject()
        TrustRecords.rememberEndpoint(all, first, "desktop.local", 47820)
        assertNull(TrustRecords.fingerprintFor(all, "desktop.local", 47820))
    }

    @Test
    fun pairingWithAnEmptyOptionalPinStillStoresTheAuthenticatedFingerprint() {
        // The user typed no pin; the fingerprint comes from the completed SAS handshake.
        var all = JSONObject()
        all = TrustRecords.put(all, first, "desktop", "id", "linux", "654321", now)
        all = TrustRecords.rememberEndpoint(all, first, "10.0.0.2", 47820)
        assertTrue(TrustRecords.isTrusted(all, first))
        assertEquals(first, TrustRecords.fingerprintFor(all, "10.0.0.2", 47820))
    }
}
