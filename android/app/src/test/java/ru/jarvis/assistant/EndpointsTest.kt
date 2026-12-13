package ru.jarvis.assistant
import org.junit.Assert.*
import org.junit.Test

class EndpointsTest {
    @Test fun privateIpShortcutKeepsTheNetworkOptIn() {
        assertEquals("http://192.168.1.3:8765", Endpoints.pairingAddress(" 192.168.1.3 ", true))
        assertEquals("http://10.0.0.2:8999", Endpoints.pairingAddress("10.0.0.2:8999", true))
        assertEquals("https://example.org/shelter", Endpoints.pairingAddress("https://example.org/shelter/", false))
        assertThrows(IllegalArgumentException::class.java) { Endpoints.pairingAddress("192.168.1.3", false) }
        for (bad in listOf("8.8.8.8", "10.0.0.1:", "10.0.0.1:99999", "10.0.0.1:0", "10.0.0.1@public.com")) {
            assertThrows(IllegalArgumentException::class.java) { Endpoints.pairingAddress(bad, true) }
        }
    }
    @Test fun storedCloudKeyOnlyWorksForTheSameOrigin() {
        val old = "https://example.com/v1"
        val other = "https://other.example/v1"
        assertEquals("old", Endpoints.cloudKey(old, "https://EXAMPLE.com:443/v2", "old", ""))
        assertEquals("new", Endpoints.cloudKey(old, other, "old", "new"))
        for (entered in listOf("", "old")) {
            assertThrows(IllegalArgumentException::class.java) { Endpoints.cloudKey(old, other, "old", entered) }
        }
        assertThrows(IllegalArgumentException::class.java) { Endpoints.cloudKey("", old, "", "") }
    }
    @Test fun changingServerOriginRequiresNewCredentials() {
        assertTrue(Endpoints.sameOrigin("https://example.com/v1", "https://EXAMPLE.com:443/v2"))
        assertFalse(Endpoints.sameOrigin("https://example.com/v1", "https://other.example.com/v1"))
        assertFalse(Endpoints.sameOrigin("http://localhost:8080/v1", "http://localhost:8081/v1"))
    }

    @Test fun localHttpNeedsExplicitOptIn() {
        assertThrows(IllegalArgumentException::class.java) { Endpoints.checked("http://192.168.1.5:8765", false) }
        assertEquals("http://192.168.1.5:8765", Endpoints.checked("http://192.168.1.5:8765/", true))
    }
    @Test fun keysAndPublicPlainHttpAreRejected() {
        listOf("http://example.com", "http://192.168.1.2.evil.test", "https://user:password@example.com", "https://example.com?token=abc").forEach {
            assertThrows(IllegalArgumentException::class.java) { Endpoints.checked(it, true) }
        }
        assertEquals("https://example.com/v1", Endpoints.checked("https://example.com/v1", false))
    }
}
