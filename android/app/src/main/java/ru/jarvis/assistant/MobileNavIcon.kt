package ru.jarvis.assistant

import android.content.Context
import android.content.res.ColorStateList
import android.widget.ImageView

internal class MobileNavIcon(context: Context, kind: String, color: Int) : ImageView(context) {
    init {
        setImageResource(when (kind) {
            "start" -> R.drawable.ic_home
            "character" -> R.drawable.ic_user_round
            "home" -> R.drawable.ic_message_square_text
            "commands" -> R.drawable.ic_terminal
            "pc" -> R.drawable.ic_monitor
            "files" -> R.drawable.ic_folder_open
            else -> R.drawable.ic_settings_2
        })
        scaleType = ScaleType.FIT_CENTER
        imageTintList = ColorStateList.valueOf(color)
        importantForAccessibility = IMPORTANT_FOR_ACCESSIBILITY_NO
    }
}
