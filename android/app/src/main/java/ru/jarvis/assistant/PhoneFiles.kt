package ru.jarvis.assistant

import android.content.ContentResolver
import android.net.Uri
import android.provider.OpenableColumns
import android.util.Base64
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.net.HttpURLConnection
import java.net.URI

internal class PhoneFiles(private val cache: File, private val resolver: ContentResolver) {
    companion object { const val MAX_BYTES = 16L * 1024 * 1024 }

    private fun connect(base: String, path: String, token: String, lan: Boolean): HttpURLConnection {
        require(token.isNotBlank())
        return (URI(Endpoints.checked(base, lan) + path).toURL().openConnection() as HttpURLConnection).apply {
            connectTimeout = 7000
            readTimeout = 12000
            instanceFollowRedirects = false
            setRequestProperty("Authorization", "Bearer $token")
        }
    }

    private fun copy(input: InputStream, output: OutputStream, limit: Long): Long {
        val bytes = ByteArray(65536)
        var size = 0L
        while (true) {
            if (Thread.currentThread().isInterrupted) throw InterruptedException()
            val read = input.read(bytes)
            if (read < 0) return size
            size += read
            require(size <= limit) { "Файл больше 16 МБ или не совпадает с заявленным размером." }
            output.write(bytes, 0, read)
        }
    }

    private fun checkResponse(connection: HttpURLConnection, expected: Int) {
        val code = connection.responseCode
        if (code == expected) return
        val error = connection.errorStream?.use { source ->
            val bytes = ByteArray(2048)
            val read = source.read(bytes)
            if (read > 0) runCatching { JSONObject(bytes.decodeToString(0, read)).optString("error") }.getOrNull()
            else null
        }
        throw IOException(error?.take(180)?.takeIf(String::isNotBlank) ?: "Сервер ответил: $code")
    }

    fun upload(base: String, token: String, lan: Boolean, uri: Uri): JSONObject {
        require(uri.scheme == ContentResolver.SCHEME_CONTENT)
        val name = resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use {
            if (it.moveToFirst()) it.getString(0) else null
        } ?: error("Не удалось прочитать имя файла.")
        val file = File.createTempFile("phone-share-", ".part", cache)
        try {
            val stream = resolver.openInputStream(uri) ?: error("Не удалось открыть выбранный файл.")
            stream.use { source -> file.outputStream().use { copy(source, it, MAX_BYTES) } }
            val connection = connect(base, "/api/files/upload", token, lan)
            try {
                connection.requestMethod = "POST"
                connection.doOutput = true
                connection.setRequestProperty("Content-Type", "application/octet-stream")
                connection.setRequestProperty("X-Shelter-Filename", Base64.encodeToString(name.encodeToByteArray(), Base64.URL_SAFE or Base64.NO_WRAP))
                connection.setFixedLengthStreamingMode(file.length())
                connection.outputStream.use { target -> file.inputStream().use { copy(it, target, file.length()) } }
                checkResponse(connection, 201)
                val response = java.io.ByteArrayOutputStream()
                connection.inputStream.use { copy(it, response, 2048) }
                return JSONObject(response.toString("UTF-8"))
            } finally { connection.disconnect() }
        } finally { file.delete() }
    }

    fun download(base: String, token: String, lan: Boolean, id: String, uri: Uri) {
        require(Regex("[a-f0-9]{64}").matches(id) && uri.scheme == ContentResolver.SCHEME_CONTENT)
        val file = File.createTempFile("phone-read-", ".part", cache)
        try {
            val connection = connect(base, "/api/files/download?id=$id", token, lan)
            try {
                checkResponse(connection, 200)
                require(connection.contentType?.substringBefore(';') == "application/octet-stream") { "Сервер вернул не файл." }
                val length = connection.getHeaderFieldLong("Content-Length", -1)
                require(length in 0..MAX_BYTES) { "Неверный размер файла." }
                connection.inputStream.use { source ->
                    file.outputStream().use { require(copy(source, it, length) == length) { "Файл скачан не полностью." } }
                }
            } finally { connection.disconnect() }
            val output = resolver.openOutputStream(uri, "wt") ?: error("Не удалось записать выбранный файл.")
            output.use { target -> file.inputStream().use { copy(it, target, file.length()) } }
        } finally { file.delete() }
    }
}
