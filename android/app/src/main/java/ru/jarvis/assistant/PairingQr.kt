package ru.jarvis.assistant

import java.net.URI
import java.net.URLDecoder

/** A scanned pairing request, never used until the user confirms the displayed endpoint. */
internal class PairingQr private constructor(val endpoint: String, val code: String, val lan: Boolean) {
    companion object {
        private val digits = Regex("[0-9]{6}")
        private val endpointSyntax = Regex("[A-Za-z0-9:/._~\\[\\]\\-]+")
        private val pathPiece = Regex("[A-Za-z0-9._~\\-]{1,100}")
        private val octet = Regex("(?:0|[1-9][0-9]{0,2})")

        fun parse(payload: String): PairingQr? = runCatching { validate(payload) }.getOrNull()

        private fun validate(payload: String): PairingQr {
            require(payload.length in 20..2048)
            val qr = URI(payload)
            require(qr.scheme == "shelter" && qr.rawAuthority == "pair" &&
                qr.rawPath.isNullOrEmpty() && qr.rawFragment == null)
            val fields = requireNotNull(qr.rawQuery).split('&')
            require(fields.size == 3)
            val parts = mutableMapOf<String, String>()
            for (field in fields) {
                val name = field.substringBefore('=')
                val value = field.substringAfter('=', "")
                require(name in setOf("v", "endpoint", "code") && value.isNotEmpty() &&
                    parts.put(name, value) == null)
            }
            require(parts["v"] == "1")
            val code = requireNotNull(parts["code"])
            require(digits.matches(code))
            val encoded = requireNotNull(parts["endpoint"])
            // Delimiters in an endpoint may only come from the component encoding.
            require(encoded.all { it in 'a'..'z' || it in 'A'..'Z' || it in '0'..'9' || it in "-._~%" })
            val raw = URLDecoder.decode(encoded, "UTF-8")
            require(raw.length in 8..512 && endpointSyntax.matches(raw))
            val endpoint = URI(raw)
            require(endpoint.scheme in setOf("http", "https") && endpoint.host?.isNotEmpty() == true)
            require(endpoint.port == -1 || endpoint.port in 1..65535)
            require(endpoint.rawUserInfo == null && endpoint.rawQuery == null && endpoint.rawFragment == null)
            require(!endpoint.rawAuthority.endsWith(':'))
            val path = endpoint.rawPath.orEmpty()
            val trimmed = path.removeSuffix("/")
            require(trimmed.isEmpty() || trimmed.startsWith("/") && trimmed.drop(1).split('/').all {
                it != "." && it != ".." && pathPiece.matches(it)
            })
            val lan = endpoint.scheme == "http"
            require(!lan || privateIpv4(endpoint.host))
            return PairingQr(raw.removeSuffix("/"), code, lan)
        }

        private fun privateIpv4(host: String): Boolean {
            val strings = host.split('.')
            if (strings.size != 4 || !strings.all(octet::matches)) return false
            val bytes = strings.map(String::toInt)
            if (bytes.any { it !in 0..255 }) return false
            return bytes[0] == 10 || bytes[0] == 172 && bytes[1] in 16..31 ||
                bytes[0] == 192 && bytes[1] == 168
        }
    }
}
