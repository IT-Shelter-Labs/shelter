package ru.jarvis.assistant

import android.content.ContentResolver
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import com.google.zxing.BinaryBitmap
import com.google.zxing.DecodeHintType
import com.google.zxing.RGBLuminanceSource
import com.google.zxing.ReaderException
import com.google.zxing.common.HybridBinarizer
import com.google.zxing.qrcode.QRCodeReader
import java.io.FilterInputStream
import java.io.IOException
import java.io.InputStream

/** Decode only the image explicitly chosen via the system picker, offline and in bounded memory. */
internal object QrPairImages {
    private const val MAX_EDGE = 1536
    private const val MAX_SOURCE_EDGE = 24000
    private const val MAX_BYTES = 16L * 1024 * 1024

    fun decode(resolver: ContentResolver, uri: Uri): String? {
        require(uri.scheme == ContentResolver.SCHEME_CONTENT)
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        open(resolver, uri).use { BitmapFactory.decodeStream(it, null, bounds) }
        if (bounds.outWidth !in 1..MAX_SOURCE_EDGE || bounds.outHeight !in 1..MAX_SOURCE_EDGE) return null
        var sample = 1
        val edge = maxOf(bounds.outWidth, bounds.outHeight)
        while ((edge + sample - 1) / sample > MAX_EDGE) sample *= 2
        val options = BitmapFactory.Options().apply {
            inSampleSize = sample
            inPreferredConfig = Bitmap.Config.ARGB_8888
            inScaled = false
        }
        val bitmap = open(resolver, uri).use { BitmapFactory.decodeStream(it, null, options) } ?: return null
        try {
            if (bitmap.width !in 1..MAX_EDGE || bitmap.height !in 1..MAX_EDGE) return null
            val pixels = IntArray(bitmap.width * bitmap.height)
            bitmap.getPixels(pixels, 0, bitmap.width, 0, 0, bitmap.width, bitmap.height)
            val luminance = RGBLuminanceSource(bitmap.width, bitmap.height, pixels)
            for (source in listOf(luminance, luminance.invert())) {
                try {
                    return QRCodeReader().decode(BinaryBitmap(HybridBinarizer(source)),
                        mapOf(DecodeHintType.TRY_HARDER to true)).text
                } catch (_: ReaderException) {
                    // A second pass handles light modules on a dark background.
                }
            }
            return null
        } finally {
            bitmap.recycle()
        }
    }

    private fun open(resolver: ContentResolver, uri: Uri): InputStream =
        LimitedStream(resolver.openInputStream(uri) ?: throw IOException("Cannot read selected image"))

    private class LimitedStream(source: InputStream) : FilterInputStream(source) {
        private var remaining = MAX_BYTES

        override fun read(): Int {
            checkBudget()
            val value = super.read()
            if (value >= 0) remaining--
            return value
        }

        override fun read(buffer: ByteArray, offset: Int, length: Int): Int {
            if (length == 0) return 0
            checkBudget()
            val count = super.read(buffer, offset, minOf(length.toLong(), remaining).toInt())
            if (count > 0) remaining -= count
            return count
        }

        override fun skip(count: Long): Long {
            if (count <= 0) return 0
            checkBudget()
            val skipped = super.skip(minOf(count, remaining))
            remaining -= skipped
            return skipped
        }

        override fun markSupported() = false
        override fun reset() = throw IOException("No rewind on bounded stream")

        private fun checkBudget() {
            if (remaining <= 0) throw IOException("Selected image exceeds read limit")
            if (Thread.currentThread().isInterrupted) throw InterruptedException()
        }
    }
}
