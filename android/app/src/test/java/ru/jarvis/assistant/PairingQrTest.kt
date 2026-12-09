package ru.jarvis.assistant

import org.junit.Assert.*
import org.junit.Test
import java.net.URLEncoder

class PairingQrTest {
    private fun make(endpoint: String, code: String = "024681") =
        "shelter://pair?v=1&endpoint=" + URLEncoder.encode(endpoint, "UTF-8") + "&code=" + code

    @Test fun recognizesDesktopFormatAndPreservesEndpointScheme() {
        val https = requireNotNull(PairingQr.parse(make("https://pc.example.org:8443/mobile/")))
        assertEquals("https://pc.example.org:8443/mobile", https.endpoint)
        assertEquals("024681", https.code)
        assertFalse(https.lan)
        val http = requireNotNull(PairingQr.parse(make("http://192.168.1.25:8765")))
        assertTrue(http.lan)
        assertEquals("http://192.168.1.25:8765", http.endpoint)
        assertNotNull(PairingQr.parse(make("https://[fd00::7]:8765")))
    }

    @Test fun rejectsOtherQrFormatsAndParameterTricks() {
        val valid = make("https://pc.example.org")
        for (invalid in listOf(
            "https://pc.example.org", valid + "&code=567890", valid + "&token=abc", valid + "#other",
            valid.replace("shelter://pair?", "shelter://pair/?"), valid.replace("shelter://pair?", "shelter://pair:4?"),
            valid.replace("v=1", "v=2"), valid.replace("v=1", "v=%31"), valid.replace("024681", "12345"),
            valid.replace("024681", "%3024681"), valid.replace("%3A%2F%2F", "://"),
            " " + valid, valid.replace("%3A%2F%2F", "%3Z%2F%2F"),
        )) {
            assertNull(PairingQr.parse(invalid))
        }
    }

    @Test fun acceptsOnlyPrivateIpv4ForCleartextQrAndRejectsCredentialOrPathInjection() {
        for (safe in listOf("http://10.1.2.3", "http://172.16.0.4", "http://172.31.0.4", "http://192.168.1.2")) {
            assertNotNull(PairingQr.parse(make(safe)))
        }
        for (unsafe in listOf(
            "http://pc.example.org", "http://home.local", "http://localhost", "http://127.0.0.1",
            "http://172.32.0.1", "http://192.168.00.1", "http://192.168.1.999", "http://169.254.1.2",
            "https://user:pass@pc.example.org", "https://pc.example.org?token=abc", "https://pc.example.org#x",
            "https://pc.example.org:0", "https://pc.example.org:65536", "https://pc.example.org:",
            "https://pc.example.org/a/../b", "https://pc.example.org//root",
            "https://pc.example.org/%2e%2e/x", "file:///etc/hosts",
        )) {
            assertNull(unsafe, PairingQr.parse(make(unsafe)))
        }
    }
}
