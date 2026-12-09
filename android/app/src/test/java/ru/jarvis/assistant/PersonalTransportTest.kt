package ru.jarvis.assistant

import org.junit.Assert.*
import org.junit.Test

class PersonalTransportTest {
    @Test fun personalDataDisallowsPlaintextLan() {
        for (host in listOf("192.168.1.15", "10.0.0.42", "desk.local", "172.20.1.2")) {
            assertFalse(Endpoints.personalChannelSecure("http://"+host+":8787"))
        }
        assertFalse(Endpoints.personalChannelSecure("https://user@desk.example"))
        assertFalse(Endpoints.personalChannelSecure("https://desk.example?token=unsafe"))
        assertTrue(Endpoints.personalChannelSecure("https://desk.example"))
        assertTrue(Endpoints.personalChannelSecure("http://127.0.0.1:8787"))
        assertTrue(Endpoints.personalChannelSecure("http://[::1]:8787"))
    }
}
