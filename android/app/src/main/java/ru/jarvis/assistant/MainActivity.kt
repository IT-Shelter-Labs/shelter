package ru.jarvis.assistant

import android.Manifest
import android.animation.ValueAnimator
import android.app.Activity
import android.app.AlertDialog
import android.app.NotificationManager
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.ColorStateList
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.Drawable
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.text.InputType
import android.text.SpannableString
import android.text.Spanned
import android.text.style.ForegroundColorSpan
import android.text.style.RelativeSizeSpan
import android.text.style.StyleSpan
import android.view.View
import android.view.ViewGroup
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.widget.*
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.first
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.Locale
import java.util.UUID

class MainActivity : Activity(), RecognitionListener {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private val prefs by lazy { getSharedPreferences("settings", MODE_PRIVATE) }
    private val labels by lazy { MobileLabels(this) }
    private val avatar by lazy { MobileAvatar(this) }
    private val vault by lazy { Vault(this) }
    private val db by lazy { History(this) }
    private val localCommands by lazy { MobileCommands(db) }
    private val deviceActions by lazy { DeviceActions(this, requestBluetooth = {
        if (Build.VERSION.SDK_INT >= 31) requestDevicePermission(Manifest.permission.BLUETOOTH_CONNECT, 10)
    }) }
    private val chat by lazy { MobileChat(applicationContext) }
    private val personal by lazy { MobilePersonal(applicationContext, chat) }
    private val brain get() = chat.brain
    private val models by lazy { ModelDownloads(this) }
    private val pc = Transport()
    private val sound = PcAudio()
    private var requestJob: Job? = null
    private var pairing = false
    private val cameraPairPermission = 18
    private val cameraPairResult = 19
    private val photoPairResult = 20
    private var downloadJob: Job? = null
    private var avatarDownload: Job? = null
    private var avatarDownloadId: String? = null
    private var avatarStatusModel: String? = null
    private var avatarDownloadMessage = ""
    private var avatarDownloadStatus: TextView? = null
    // A cancelled job still owns its files until its IO cleanup has finished.
    private val transferInProgress get() = downloadJob != null
    private var downloadState = ""
    private var downloadLabel: TextView? = null
    private var downloadProgress: ProgressBar? = null
    private var wakeLabel: TextView? = null
    private var wakeButton: Button? = null
    private lateinit var timeline: ScrollView
    private var polling: Job? = null
    private var historyRead: Job? = null
    private var started = false
    private var savingCloud = false
    private var recognizer: SpeechRecognizer? = null
    private var tts: TextToSpeech? = null
    private var ttsReady = false
    private var screen = "start"
    private var conversationOrigin = "start"
    private var settingsOrigin = "start"
    private var avatarPage = "scene"
    private var voiceSession: Button? = null
    private var powerReceiverActive = false
    private val powerReceiver = object : android.content.BroadcastReceiver() {
        override fun onReceive(context: android.content.Context, intent: Intent) {
            stage?.refreshPower()
            if (screen == "character" && avatarPage == "behavior") build()
        }
    }
    private val phoneFiles by lazy { PhoneFiles(cacheDir, contentResolver) }
    private var deskPoll: Job? = null
    private var deskBusy = false
    private var deskRefresh: ((JSONObject?, String?) -> Unit)? = null
    private var fileTransfer: Job? = null
    private var fileListJob: Job? = null
    private var selectedDownload = ""
    private var fileState = ""
    private var fileResult = false
    private var fileRows: LinearLayout? = null
    private var fileStatus: TextView? = null
    private var fileSend: Button? = null
    private var fileReady = false
    private var settingsSection = "overview"
    private var pairReturn = "pc"
    private var manualPair = false
    private var scenarioRows: LinearLayout? = null
    private var stopButton: ImageButton? = null
    private var draft = ""
    private var pcTask = false
    private var voicePermissionAction = ""
    private var resumeVoiceAfterPermission = false
    private var refreshPermissionsOnResume = false
    private var resumeScreenAfterOverlay = false
    private var statusText = ""
    private var stage: CompanionStage? = null
    private var speechId: String? = null
    private var panelPhase = "Готова помочь"
    private var panelActive = false
    private var generation = 0
    private lateinit var root: LinearLayout
    private lateinit var body: LinearLayout
    private lateinit var status: TextView
    private lateinit var input: EditText
    private lateinit var messages: LinearLayout
    private var scenarios = JSONArray()
    private var remoteMessages = JSONArray()
    private lateinit var palette: MobileAppearance
    private var background = Color.rgb(12, 21, 36)
    private var panel = Color.rgb(25, 38, 57)
    private var ink = Color.rgb(237, 245, 255)
    private var secondary = Color.rgb(166, 188, 211)
    private var accent = Color.rgb(122, 200, 187)
    private val mode get() = prefs.getString("mode", if (base.isBlank()) "cloud" else "pc")!!
    private val lan get() = chat.lan
    private val base get() = prefs.getString("pc", "")!!
    private val historyScope get() = mode + ":" + if (mode == "cloud") prefs.getString("cloud", "") + ":" + prefs.getString("model", "") else "device"
    private fun dp(n: Int) = (n * resources.displayMetrics.density).toInt()
    private fun state(text: String) {
        statusText = text
        if (!isFinishing && ::status.isInitialized) {
            status.text = labels.text(text)
            status.visibility = if (text.isNotBlank()) View.VISIBLE else View.GONE
        }
    }
    private fun fail(error: Throwable) { state(error.message?.take(240) ?: "Не удалось выполнить действие") }
    private fun companion(phase: String, active: Boolean = true) {
        panelPhase = phase
        panelActive = active
        stage?.render(labels.text(phase), active)
        updateStopAction()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (Build.VERSION.SDK_INT >= 30) window.setDecorFitsSystemWindows(false)
        if (Build.VERSION.SDK_INT >= 29) window.isNavigationBarContrastEnforced = false
        screen = savedInstanceState?.getString("screen")
            ?: "start"
        conversationOrigin = savedInstanceState?.getString("conversationOrigin") ?: "start"
        avatarPage = savedInstanceState?.getString("avatarPage") ?: "scene"
        settingsOrigin = savedInstanceState?.getString("settingsOrigin") ?: "start"
        settingsSection = savedInstanceState?.getString("settingsSection") ?: "overview"
        pairReturn = savedInstanceState?.getString("pairReturn") ?: "pc"
        manualPair = savedInstanceState?.getBoolean("manualPair") == true
        if (intent.action == WakeService.SHOW_COMPANION) screen = "home"
        if (intent.action == MobilePersonal.OPEN) screen = "personal"
        draft = savedInstanceState?.getString("draft").orEmpty()
        pcTask = savedInstanceState?.getBoolean("pcTask") == true
        selectedDownload = savedInstanceState?.getString("selectedDownload").orEmpty()
        voicePermissionAction = savedInstanceState?.getString("voicePermissionAction").orEmpty()
        resumeVoiceAfterPermission = savedInstanceState?.getBoolean("resumeVoiceAfterPermission") == true
        refreshPermissionsOnResume = savedInstanceState?.getBoolean("refreshPermissionsOnResume") == true
        resumeScreenAfterOverlay = savedInstanceState?.getBoolean("resumeScreenAfterOverlay") == true
        tts = TextToSpeech(this) { result ->
            if (result == TextToSpeech.SUCCESS) applyTts()
        }
        tts?.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
            override fun onStart(id: String?) { runOnUiThread { if (id == speechId) companion("Отвечаю") } }
            override fun onDone(id: String?) = finishSpeech(id)
            @Deprecated("Compatibility callback for installed speech engines")
            override fun onError(id: String?) = finishSpeech(id)
            override fun onStop(id: String?, interrupted: Boolean) = finishSpeech(id)
        })
        build()
        scope.launch {
            WakeService.status.collect {
                updateWakeUi()
                if (screen == "tiktok" && started) build()
                when (it) {
                    "Скажите просьбу" -> companion("Слушаю")
                    "Обрабатываю просьбу…" -> companion("Готовлю ответ")
                    "Озвучиваю ответ…" -> companion("Отвечаю")
                    WakeService.WAITING, WakeService.WAITING_EN -> companion("Жду голосового вызова", false)
                    WakeService.HANDS_FREE -> companion("Управляю приложениями")
                    "" -> if (panelPhase in setOf("Жду голосового вызова", "Слушаю", "Управляю приложениями")) companion("Готова помочь", false)
                }
                if (chatScreen() && mode != "pc" && requestJob?.isActive != true &&
                    (it == WakeService.WAITING || it == WakeService.WAITING_EN)) renderHistory()
            }
        }
    }
    override fun onSaveInstanceState(outState: Bundle) {
        outState.putString("screen", screen)
        outState.putString("conversationOrigin", conversationOrigin)
        outState.putString("avatarPage", avatarPage)
        outState.putString("settingsOrigin", settingsOrigin)
        outState.putString("settingsSection", settingsSection)
        outState.putString("pairReturn", pairReturn)
        outState.putBoolean("manualPair", manualPair)
        outState.putString("selectedDownload", selectedDownload)
        outState.putBoolean("pcTask", pcTask)
        outState.putString("voicePermissionAction", voicePermissionAction)
        outState.putBoolean("resumeVoiceAfterPermission", resumeVoiceAfterPermission)
        outState.putBoolean("refreshPermissionsOnResume", refreshPermissionsOnResume)
        outState.putBoolean("resumeScreenAfterOverlay", resumeScreenAfterOverlay)
        outState.putString("draft", if (chatScreen() && ::input.isInitialized) input.text.toString() else draft)
        super.onSaveInstanceState(outState)
    }
    override fun onStart() {
        super.onStart()
        started = true
        val powerChanges = android.content.IntentFilter(android.os.PowerManager.ACTION_POWER_SAVE_MODE_CHANGED)
        androidx.core.content.ContextCompat.registerReceiver(this, powerReceiver, powerChanges,
            androidx.core.content.ContextCompat.RECEIVER_NOT_EXPORTED)
        powerReceiverActive = true
        CompanionOverlay.activityVisible.value = true
        personal.schedule()
        scope.launch { personal.pollNotices() }
        startPolling()
        startDeskPolling()
    }
    override fun onResume() {
        super.onResume()
        if (refreshPermissionsOnResume) {
            refreshPermissionsOnResume = false
            if (resumeScreenAfterOverlay) {
                resumeScreenAfterOverlay = false
                resumeVoiceAfterPermission = Settings.canDrawOverlays(this)
                if (!resumeVoiceAfterPermission) voicePermissionAction = ""
                window.decorView.post { resumeAfterPermission() }
            }
            if (screen in setOf("settings", "commands", "character", "tiktok")) { build(); return }
        }
        stage?.refreshPower()
        if (screen == "settings" || screen == "start") updateWakeUi()
        if (screen == "character" && avatarPage == "behavior") build()
        if (screen == "tiktok") { statusText = ""; build() }
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) resumeAfterPermission()
    }

    private fun resumeAfterPermission() {
        if (!resumeVoiceAfterPermission || !hasWindowFocus() || isFinishing) return
        resumeVoiceAfterPermission = false
        val action = voicePermissionAction
        voicePermissionAction = ""
        if (action == "permission") {
            state("Микрофон разрешён.")
            if (screen == "settings") build()
        } else if (action.isNotEmpty()) allowMicrophone(action)
    }
    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        if (intent.action == WakeService.SHOW_COMPANION) navigate("home")
        if (intent.action == MobilePersonal.OPEN) navigate("personal")
    }
    private fun finishSpeech(id: String?) {
        runOnUiThread {
            if (id == speechId) {
                speechId = null
                companion("Готова помочь", false)
            }
        }
    }
    @Deprecated("Compatibility callback for Android back navigation")
    override fun onBackPressed() {
        if (parentScreen() != null || screen != "start") goBack()
        else super.onBackPressed()
    }

    private fun parentScreen(): String? = when (screen) {
        "conversation" -> conversationOrigin
        "commands", "tiktok" -> "start"
        "pair" -> pairReturn
        "files", "personal" -> "pc"
        "settings" -> if (settingsSection != "overview") "settings" else settingsOrigin
        else -> null
    }

    private fun goBack() {
        when (screen) {
            "pair" -> if (!pairing) navigate(pairReturn)
            "settings" -> if (settingsSection != "overview") showSettings("overview") else navigate(settingsOrigin)
            else -> navigate(parentScreen() ?: "start")
        }
    }

    override fun onStop() {
        started = false
        if (powerReceiverActive) {
            unregisterReceiver(powerReceiver)
            powerReceiverActive = false
        }
        CompanionOverlay.activityVisible.value = false
        companion("Готова помочь", false)
        deskPoll?.cancel()
        polling?.cancel(); recognizer?.cancel(); sound.stop(); tts?.stop()
        requestJob?.cancel(); chat.cancel()
        super.onStop()
    }
    override fun onDestroy() {
        recognizer?.destroy(); sound.close(); tts?.shutdown(); pc.cancel(); chat.cancel()
        scope.cancel()
        CoroutineScope(Dispatchers.IO).launch { chat.closeLocal(); db.close() }
        super.onDestroy()
    }

    private fun text(value: String, size: Float = 15f, translate: Boolean = true) = TextView(this).apply {
        text = if (translate) labels.text(value) else value
        textSize = size
        setTextColor(ink)
        setPadding(0, dp(4), 0, dp(4))
        setLineSpacing(dp(2).toFloat(), 1f)
    }
    private fun column() = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
    private fun rounded(color: Int): GradientDrawable = if (color == panel) {
        palette.surface(dp(18).toFloat(), dp(1))
    } else GradientDrawable().apply {
        setColor(color)
        cornerRadius = dp(18).toFloat()
        setStroke(dp(1), withAlpha(secondary, 42))
    }
    private fun ripple(surface: Drawable, color: Int = accent) = RippleDrawable(
        ColorStateList(
            arrayOf(intArrayOf(android.R.attr.state_focused), intArrayOf()),
            intArrayOf(withAlpha(color, 66), withAlpha(color, 44)),
        ), surface, null,
    )
    private fun Button.leadingIcon(resource: Int, color: Int = secondary, size: Int = 17) {
        val icon = getDrawable(resource)?.mutate()?.apply {
            setTint(color)
            setBounds(0, 0, dp(size), dp(size))
        }
        setCompoundDrawablesRelative(icon, null, null, null)
        compoundDrawablePadding = dp(7)
    }

    private fun button(label: String, translate: Boolean = true, action: () -> Unit) = Button(this).apply {
        text = if (translate) labels.text(label) else label
        isAllCaps = false
        setTextColor(actionText(ink))
        textSize = 14f
        minHeight = dp(48); minimumHeight = dp(48)
        minWidth = 0; minimumWidth = 0
        background = ripple(rounded(panel))
        setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL)); elevation = 0f; stateListAnimator = null
        setPadding(dp(10), dp(5), dp(10), dp(5)); setOnClickListener { action() }
    }
    private fun actionText(on: Int) = ColorStateList(
        arrayOf(intArrayOf(-android.R.attr.state_enabled), intArrayOf()),
        intArrayOf(composite(withAlpha(secondary, 116), panel), on),
    )

    private fun checkbox() = CheckBox(this).apply {
        setTextColor(ink)
        minHeight = dp(48)
        buttonTintList = ColorStateList(arrayOf(intArrayOf(android.R.attr.state_checked), intArrayOf()), intArrayOf(accent, secondary))
    }

    private fun choice(title: String, items: List<String>, index: Int) = Spinner(this).apply {
        adapter = object : ArrayAdapter<String>(this@MainActivity, android.R.layout.simple_spinner_item, items) {
            override fun getView(position: Int, view: View?, parent: ViewGroup): View =
                (super.getView(position, view, parent) as TextView).apply {
                    setTextColor(ink)
                    textSize = 14f
                    setPadding(dp(12), dp(8), dp(4), dp(8))
                }

            override fun getDropDownView(position: Int, view: View?, parent: ViewGroup): View =
                (super.getDropDownView(position, view, parent) as TextView).apply { setTextColor(ink) }
        }.apply { setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item) }
        backgroundTintList = ColorStateList.valueOf(secondary)
        setPopupBackgroundDrawable(rounded(panel))
        minimumHeight = dp(48)
        contentDescription = labels.text(title)
        setSelection(index)
    }

    private fun Button.selectedStyle(selected: Boolean) {
        isSelected = selected
        background = ripple(rounded(if (selected) palette.tintedPanel(32) else panel))
        setTextColor(if (selected) accent else ink)
        setTypeface(null, if (selected) Typeface.BOLD else Typeface.NORMAL)
    }
    private fun row(vararg views: View, reflow: Boolean = true): LinearLayout = AdaptiveRow(this, reflow).apply {
        orientation = LinearLayout.HORIZONTAL
        views.forEach { addView(it, LinearLayout.LayoutParams(0, -2, 1f).apply { setMargins(dp(3), dp(4), dp(3), dp(4)) }) }
    }
    private fun field(parent: LinearLayout, label: String, value: String = "", secret: Boolean = false): EditText {
        val fieldId = View.generateViewId()
        parent.addView(text(label, 13f).apply { setTextColor(secondary); labelFor = fieldId })
        return EditText(this).apply {
            setText(value); setTextColor(ink); setHintTextColor(secondary); textSize = 14f
            id = fieldId
            isSingleLine = true
            inputType = if (secret) InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD else InputType.TYPE_CLASS_TEXT
            background = rounded(panel); setPadding(dp(12), dp(7), dp(12), dp(7))
            minimumHeight = dp(48)
            parent.addView(this, LinearLayout.LayoutParams(-1, -2))
        }
    }
    private fun card(parent: LinearLayout, title: String): LinearLayout = column().apply {
        background = palette.surface(dp(20).toFloat(), dp(1)); setPadding(dp(16), dp(12), dp(16), dp(16))
        parent.addView(this, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(12) })
        addView(text(title, 17f).apply {
            setTypeface(null, Typeface.BOLD)
            if (Build.VERSION.SDK_INT >= 28) isAccessibilityHeading = true
        })
    }
    private fun build() {
        historyRead?.cancel()
        deskPoll?.cancel()
        deskRefresh = null
        fileListJob?.cancel()
        fileRows = null
        fileStatus = null
        fileSend = null
        palette = MobileAppearance.read(this)
        background = palette.background
        panel = palette.panel
        ink = palette.ink
        secondary = palette.secondary
        accent = palette.accent
        downloadLabel = null
        downloadProgress = null
        wakeLabel = null
        wakeButton = null
        stage = null
        scenarioRows = null
        stopButton = null
        voiceSession = null
        avatarDownloadStatus = null
        val configuration = resources.configuration
        val showNavigation = parentScreen() == null
        val rail = showNavigation && configuration.screenWidthDp >= 520 &&
            (configuration.screenWidthDp > configuration.screenHeightDp || configuration.screenWidthDp >= 720)
        val railWidth = if (rail) 96 else 0
        val gutter = dp(maxOf(16, (configuration.screenWidthDp - railWidth - 680) / 2))
        val shell = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            background = palette.backdrop()
        }
        root = column().apply {
            setPadding(gutter, dp(12), gutter, dp(8))
        }
        shell.addView(root, LinearLayout.LayoutParams(0, -1, 1f))
        var navigation: View? = null
        if (Build.VERSION.SDK_INT >= 30) shell.setOnApplyWindowInsetsListener { v, insets ->
            val bars = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout())
            val ime = insets.getInsets(WindowInsets.Type.ime())
            v.setPadding(bars.left, bars.top, bars.right, maxOf(bars.bottom, ime.bottom))
            navigation?.visibility = if (insets.isVisible(WindowInsets.Type.ime())) View.GONE else View.VISIBLE
            insets
        }
        setContentView(shell)
        if (Build.VERSION.SDK_INT >= 30) {
            val flags = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS or WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS
            window.insetsController?.setSystemBarsAppearance(0, flags)
            window.isNavigationBarContrastEnforced = false
        } else {
            window.statusBarColor = background
            window.navigationBarColor = background
            @Suppress("DEPRECATION")
            window.decorView.systemUiVisibility = 0
        }
        val header = LinearLayout(this).apply {
            gravity = android.view.Gravity.CENTER_VERTICAL
            minimumHeight = dp(52)
        }
        val screenTitle = when (screen) {
            "settings" -> settingsTitle()
            "commands" -> "Команды"
            "home" -> "Чат"
            "tiktok" -> "Голос в TikTok"
            "character" -> "Персонаж"
            "pc" -> "Мой компьютер"
            "pair" -> "Подключить компьютер"
            "files" -> "Файлы"
            "conversation" -> "Разговор"
            "personal" -> "Почта и календарь"
            else -> getString(R.string.app_name)
        }
        if (parentScreen() != null) header.addView(iconAction("Назад", R.drawable.ic_arrow_left) { goBack() },
            LinearLayout.LayoutParams(dp(48), dp(48)).apply { marginEnd = dp(4) })
        if (screen == "start") header.addView(brandIcon(),
            LinearLayout.LayoutParams(dp(40), dp(40)).apply { marginEnd = dp(10) })
        header.addView(text(screenTitle, 25f).apply {
            setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL))
            if (Build.VERSION.SDK_INT >= 28) isAccessibilityHeading = true
        }, LinearLayout.LayoutParams(0, -2, 1f))
        if (showNavigation) header.addView(iconAction("Настройки", R.drawable.ic_settings_2) {
            showSettings("overview")
        }, LinearLayout.LayoutParams(dp(48), dp(48)).apply { marginEnd = dp(8) })
        if (screen == "home" && configuration.fontScale < 1.45f) header.addView(button("3D", translate = false) { navigate("conversation") }.apply {
            leadingIcon(R.drawable.ic_user_round, accent)
            contentDescription = labels.text("Разговор с 3D-персонажем")
        })
        root.addView(header)
        val defaultStatus = when (mode) {
            "pc" -> if (pcLinked()) "Подключение к компьютеру" else "Компьютер не подключён"
            "cloud" -> prefs.getString("model", "").orEmpty().ifBlank { "Команды работают без настройки" }
            else -> "На устройстве"
        }
        status = text(statusText.ifBlank { defaultStatus }, 13f).apply {
            setTextColor(secondary); accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
            visibility = if (screen != "home" && statusText.isBlank()) View.GONE else View.VISIBLE
        }
        root.addView(status, LinearLayout.LayoutParams(-2, -2))
        val scroll = ScrollView(this).apply { isFillViewport = true; clipToPadding = false; setPadding(0, dp(12), 0, dp(8)) }
        timeline = scroll
        body = column()
        scroll.addView(body)
        root.addView(scroll, LinearLayout.LayoutParams(-1, 0, 1f))
        when (screen) {
            "start" -> dashboard()
            "tiktok" -> videoControls()
            "settings" -> settings()
            "commands" -> commands()
            "character" -> character()
            "pc" -> computerScreen()
            "pair" -> pairScreen()
            "personal" -> personalScreen()
            "files" -> filesScreen()
            "conversation" -> home(immersive = true)
            else -> home()
        }
        if (showNavigation) {
            val tabs = arrayOf(
                tab("Главная", "start"), tab("Чат", "home"), tab("Персонаж", "character"), tab("ПК", "pc"),
            )
            val nav = if (rail) {
                val scrollNavigation = ScrollView(this).apply {
                    isFillViewport = true
                    isVerticalScrollBarEnabled = false
                    addView(column().apply {
                        gravity = android.view.Gravity.CENTER_VERTICAL
                        setPadding(dp(4), dp(4), dp(4), dp(4))
                        for (tab in tabs) addView(tab, LinearLayout.LayoutParams(-1, -2))
                    })
                }
                shell.addView(scrollNavigation, 0, LinearLayout.LayoutParams(dp(railWidth), -1).apply {
                    marginStart = dp(8)
                    topMargin = dp(12)
                    bottomMargin = dp(8)
                })
                scrollNavigation
            } else {
                row(*tabs, reflow = false).apply {
                    setPadding(dp(2), 0, dp(2), 0)
                    root.addView(this, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(8) })
                }
            }
            nav.background = palette.surface(dp(22).toFloat(), dp(1))
            navigation = nav
        }
        window.decorView.requestApplyInsets()
        startDeskPolling()
    }

    private fun tab(label: String, target: String) = column().apply {
        val active = screen == target
        val color = if (active) accent else secondary
        val tint = withAlpha(accent, if (active) 34 else 0)
        background = ripple(GradientDrawable().apply { setColor(tint); cornerRadius = dp(17).toFloat() })
        isSelected = active
        isFocusable = true
        gravity = android.view.Gravity.CENTER
        minimumHeight = dp(54)
        setPadding(dp(1), dp(6), dp(1), dp(5))
        addView(MobileNavIcon(context, target, color), LinearLayout.LayoutParams(dp(23), dp(23)))
        val shown = if (target == "character" && (resources.configuration.screenWidthDp < 380 ||
            resources.configuration.fontScale >= 1.25f)) "3D" else label
        addView(text(shown, 12f).apply {
            maxLines = 2
            ellipsize = android.text.TextUtils.TruncateAt.END
            gravity = android.view.Gravity.CENTER
            setTextColor(color)
            if (active) setTypeface(null, Typeface.BOLD)
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        }, LinearLayout.LayoutParams(-1, -2))
        contentDescription = labels.text(label)
        setOnClickListener { navigate(target) }
    }

    private fun chatScreen() = screen == "home" || screen == "conversation"

    private fun navigate(target: String) {
        if (screen == target) return
        if (target == "conversation") conversationOrigin = screen
        if (target == "settings" && screen != "pair") settingsSection = "overview"
        openScreen(target)
    }

    private fun openScreen(target: String) {
        if (chatScreen() && ::input.isInitialized) draft = input.text.toString()
        recognizer?.cancel()
        // A live request holds its answer view. Stop it before changing screens.
        if (requestJob?.isActive == true && chatScreen()) stop(false)
        screen = target
        statusText = ""
        build()
        if (motionAllowed()) {
            body.translationY = dp(10).toFloat()
            body.alpha = .55f
            body.animate().alpha(1f).translationY(0f).setDuration(210)
                .setInterpolator(android.view.animation.DecelerateInterpolator(1.6f)).start()
        }
        startPolling()
    }

    private fun brandIcon() = ImageView(this).apply {
        setImageResource(R.drawable.jarvis_icon)
        scaleType = ImageView.ScaleType.FIT_CENTER
        importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
    }

    private fun iconAction(label: String, icon: Int, primary: Boolean = false, action: () -> Unit) =
        ImageButton(this).apply {
            contentDescription = labels.text(label)
            setImageResource(icon)
            imageTintList = ColorStateList.valueOf(if (primary) palette.accentInk else accent)
            background = ripple(rounded(if (primary) accent else panel), if (primary) palette.accentInk else accent)
            scaleType = ImageView.ScaleType.CENTER_INSIDE
            val space = dp(13)
            setPadding(space, space, space, space)
            minimumWidth = dp(48)
            minimumHeight = dp(48)
            setOnClickListener { action() }
        }

    private fun primary(label: String, action: () -> Unit) = button(label, action = action).apply {
        val highlight = composite(withAlpha(ink, 76), accent)
        val fill = GradientDrawable(GradientDrawable.Orientation.TL_BR, intArrayOf(highlight, accent, accent)).apply {
            cornerRadius = dp(17).toFloat()
            setStroke(dp(1), withAlpha(ink, 90))
        }
        background = ripple(android.graphics.drawable.StateListDrawable().apply {
            addState(intArrayOf(-android.R.attr.state_enabled), rounded(palette.tintedPanel(22)))
            addState(intArrayOf(), fill)
        }, palette.accentInk)
        setTextColor(actionText(palette.accentInk))
        minimumHeight = dp(52)
        textSize = 15f
    }

    private fun routeRow(parent: LinearLayout, title: String, detail: String, icon: Int, action: () -> Unit) {
        val label = listOf(title, detail).filter(String::isNotBlank).joinToString("\n", transform = labels::text)
        val grouped = parent !== body
        if (grouped && parent.childCount > 0) parent.addView(View(this).apply {
            setBackgroundColor(withAlpha(secondary, 41))
        }, LinearLayout.LayoutParams(-1, dp(1)).apply { marginStart = dp(52); marginEnd = dp(16) })
        parent.addView(button(label, translate = false, action = action).apply {
            if (grouped) background = ripple(GradientDrawable().apply { setColor(0) })
            val heading = labels.text(title)
            text = SpannableString(label).apply {
                setSpan(StyleSpan(Typeface.BOLD), 0, heading.length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
                if (detail.isNotBlank()) {
                    setSpan(ForegroundColorSpan(secondary), heading.length + 1, length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
                    setSpan(RelativeSizeSpan(0.9f), heading.length + 1, length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
                }
            }
            textSize = 16f
            gravity = android.view.Gravity.START or android.view.Gravity.CENTER_VERTICAL
            setPaddingRelative(dp(16), dp(12), dp(16), dp(12))
            leadingIcon(icon, accent, 20)
            compoundDrawablePadding = dp(14)
            val arrow = getDrawable(R.drawable.ic_chevron_right)?.mutate()?.apply {
                setTint(secondary)
                setBounds(0, 0, dp(16), dp(16))
            }
            setCompoundDrawablesRelative(compoundDrawablesRelative[0], null, arrow, null)
        }, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = if (grouped) 0 else dp(8) })
    }

    private fun spotlight(parent: LinearLayout, title: String, detail: String): LinearLayout {
        val box = column().apply {
            background = palette.spotlight(dp(24).toFloat(), dp(1))
            setPadding(dp(16), dp(16), dp(16), dp(16))
        }
        val top = LinearLayout(this).apply { gravity = android.view.Gravity.CENTER_VERTICAL }
        val copy = column()
        copy.addView(text(title, 22f).apply {
            setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL))
            if (Build.VERSION.SDK_INT >= 28) isAccessibilityHeading = true
        })
        copy.addView(text(detail, 14f).apply { setTextColor(secondary) })
        top.addView(copy, LinearLayout.LayoutParams(0, -2, 1f))
        val config = resources.configuration
        if (config.screenWidthDp >= 355 && config.fontScale < 1.35f) {
            top.addView(ReactorMark(this, accent), LinearLayout.LayoutParams(dp(84), dp(84)).apply { marginStart = dp(10) })
        }
        box.addView(top)
        parent.addView(box, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(14) })
        return box
    }

    private fun motionAllowed() = ValueAnimator.areAnimatorsEnabled() &&
        !getSystemService(android.os.PowerManager::class.java).isPowerSaveMode

    private fun shortcut(title: String, detail: String, icon: Int, target: String) = column().apply {
        setPadding(dp(15), dp(12), dp(12), dp(12))
        gravity = android.view.Gravity.CENTER_VERTICAL
        isFocusable = true
        contentDescription = labels.text(title) + ". " + labels.text(detail)
        background = ripple(palette.surface(dp(20).toFloat(), dp(1)))
        addView(ImageView(context).apply {
            setImageResource(icon)
            imageTintList = ColorStateList.valueOf(accent)
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        }, LinearLayout.LayoutParams(dp(23), dp(23)).apply { bottomMargin = dp(4) })
        addView(text(title, 17f).apply {
            setTypeface(null, Typeface.BOLD)
            setPadding(0, dp(4), 0, 0)
        })
        addView(text(detail, 13f).apply { setTextColor(secondary); setPadding(0, dp(2), 0, 0) })
        setOnClickListener { navigate(target) }
    }

    private fun dashboard() {
        val hero = column().apply {
            background = palette.spotlight(dp(28).toFloat(), dp(1))
            elevation = dp(7).toFloat()
            if (Build.VERSION.SDK_INT >= 28) outlineSpotShadowColor = accent
            clipToOutline = true
        }
        val compact = resources.configuration.let { it.screenWidthDp / it.fontScale < 300 }
        val banner = LinearLayout(this).apply {
            gravity = android.view.Gravity.CENTER_VERTICAL
            isFocusable = true
            contentDescription = labels.text(avatar.name) + " · " + labels.text("Разговор с 3D-персонажем")
            setOnClickListener { navigate("conversation") }
            background = ripple(GradientDrawable().apply { setColor(0) })
        }
        val info = column().apply {
            setPadding(dp(20), dp(16), 0, dp(12))
            addView(text("Ваш помощник", 13f).apply { setTextColor(accent); letterSpacing = .04f })
            addView(text(avatar.name, if (compact) 21f else 30f).apply { setTypeface(null, Typeface.BOLD) })
            addView(text("Открыть 3D-сцену", 14f).apply {
                setTextColor(ink)
                val arrow = getDrawable(R.drawable.ic_chevron_right)?.mutate()?.apply { setTint(accent) }
                setCompoundDrawablesRelativeWithIntrinsicBounds(null, null, arrow, null)
            })
        }
        banner.addView(info, LinearLayout.LayoutParams(0, -2, if (compact) 1.6f else 1.1f))
        banner.addView(FrameLayout(this).apply {
            addView(OrbitBackdrop(context, accent), FrameLayout.LayoutParams(-1, -1))
            addView(portrait(avatar.selected, large = true).apply {
                background = null
                clipToOutline = false
                if (avatar.selected in setOf("yuki", "manju", "imported")) {
                    scaleType = ImageView.ScaleType.FIT_CENTER
                } else {
                    scaleType = ImageView.ScaleType.CENTER_CROP
                    if (avatar.selected == "miyabi") {
                        scaleX = 1.12f
                        scaleY = 1.12f
                    }
                }
            }, FrameLayout.LayoutParams(-1, -1))
        }, LinearLayout.LayoutParams(0, dp(182), 1f))
        hero.addView(banner)
        val voice = primary("Говорить") {
            if (WakeService.status.value.isNotBlank()) stopService(Intent(this, WakeService::class.java))
            else { navigate("home"); microphone() }
        }
        voiceSession = voice
        hero.addView(voice, LinearLayout.LayoutParams(-1, -2).apply { setMargins(dp(16), dp(8), dp(16), dp(16)) })
        wakeLabel = text("", 14f).apply { setTextColor(accent); gravity = android.view.Gravity.CENTER }
        hero.addView(wakeLabel, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(12) })
        updateWakeUi()
        body.addView(hero, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(14) })
        body.addView(row(
            shortcut("Команды", "Телефон и ПК", R.drawable.ic_terminal, "commands"),
            shortcut("TikTok", "Лента без рук", R.drawable.ic_video, "tiktok"),
        ))
        body.addView(text("Подключения", 19f).apply {
            setTypeface(null, Typeface.BOLD)
            setPadding(0, dp(18), 0, dp(12))
        })
        val links = column().apply {
            background = palette.surface(dp(22).toFloat(), dp(1))
            clipToOutline = true
        }
        body.addView(links)
        val brainTitle = when (mode) {
            "pc" -> if (pcLinked()) "Мой компьютер" else "Подключите ПК или выберите модель"
            "local" -> if (models.local.isFile || models.imported.isFile) "На устройстве" else "Загрузить модель для беседы"
            else -> prefs.getString("model", "").orEmpty().ifBlank { "Команды работают без настройки" }
        }
        routeRow(links, "Нейросеть", brainTitle, R.drawable.ic_cpu) { showSettings("connection") }
        routeRow(links, "Фоновый режим", "Вызов по имени и голосовые ответы", R.drawable.ic_mic) { showSettings("voice") }
        if (!pcLinked()) routeRow(links, "Подключить компьютер", "QR-код, ссылка или адрес", R.drawable.ic_scan_line) { openPcSetup() }
        else routeRow(links, "Почта и календарь", "Подключённые аккаунты и события", R.drawable.ic_folder_open) { navigate("personal") }
    }

    private fun home(immersive: Boolean = false) {
        if (immersive) {
            stage = CompanionStage(this, palette, immersive = true).also { characterStage ->
                body.addView(characterStage, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(12) })
                characterStage.render(labels.text(panelPhase), panelActive)
                timeline.addOnLayoutChangeListener { scroll, _, top, _, bottom, _, oldTop, _, oldBottom ->
                    if (bottom - top != oldBottom - oldTop) {
                        characterStage.fitViewport(bottom - top - scroll.paddingTop - scroll.paddingBottom - dp(78))
                    }
                }
            }
            body.addView(text("Перетащите персонажа по сцене. Нажмите, чтобы он помахал.", 13f).apply { setTextColor(secondary) })
        }
        messages = column()
        body.addView(messages)
        if (mode == "pc") renderRemote() else renderHistory()
        val composer = column().apply { background = palette.surface(dp(22).toFloat(), dp(1)); setPadding(dp(8), dp(8), dp(8), dp(4)) }
        wakeLabel = text("", 12f).apply { setTextColor(accent); accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE }
        composer.addView(wakeLabel)
        input = EditText(this).apply {
            hint = labels.text("Напишите сообщение"); setHintTextColor(secondary); setTextColor(ink); textSize = 16f
            minLines = 1; maxLines = 4; minHeight = dp(48)
            background = rounded(this@MainActivity.background)
            setPadding(dp(12), dp(10), dp(12), dp(10))
            contentDescription = labels.text("Сообщение помощнику")
            setText(draft)
        }
        if (mode == "pc" && pcLinked()) {
            val chatTab = button("Чат") {}.apply { selectedStyle(!pcTask) }
            val taskTab = button("Задача ПК") {}.apply { selectedStyle(pcTask) }
            fun route(task: Boolean) {
                pcTask = task
                chatTab.selectedStyle(!task); taskTab.selectedStyle(task)
                input.hint = labels.text(if (task) "Что сделать на ПК?" else "Напишите сообщение")
            }
            chatTab.setOnClickListener { route(false) }
            taskTab.setOnClickListener { route(true) }
            route(pcTask)
            composer.addView(row(chatTab, taskTab))
        }
        val controls = LinearLayout(this).apply {
            gravity = android.view.Gravity.BOTTOM
            addView(iconAction("Говорить", R.drawable.ic_mic) { microphone() },
                LinearLayout.LayoutParams(dp(48), dp(48)).apply { marginEnd = dp(6) })
            addView(input, LinearLayout.LayoutParams(0, -2, 1f))
            stopButton = iconAction("Стоп", R.drawable.ic_square) { stop() }
            addView(stopButton, LinearLayout.LayoutParams(dp(48), dp(48)).apply { marginStart = dp(6) })
            addView(iconAction("Отправить", R.drawable.ic_send, primary = true) { send(input.text.toString()) },
                LinearLayout.LayoutParams(dp(48), dp(48)).apply { marginStart = dp(6) })
        }
        composer.addView(controls)
        composer.setPadding(dp(8), dp(4), dp(8), dp(8))
        root.addView(composer)
        updateWakeUi()
    }

    private fun emptyChat() {
        val localIssue = if (mode == "local") models.localIssue() else null
        val setup = when (mode) {
            "pc" -> if (!pcLinked()) "Подключить компьютер" else null
            "cloud" -> if (prefs.getString("cloud", "").isNullOrBlank()) "Настроить облачную модель" else null
            else -> when {
                localIssue != null -> "Сменить режим"
                !models.local.isFile && !models.imported.isFile -> "Загрузить модель для беседы"
                else -> null
            }
        }
        val hint = when {
            setup == null -> "Напишите сообщение или нажмите «Говорить»."
            mode == "pc" -> "Подключите компьютер, чтобы использовать его модели и голос."
            else -> "Команды телефона доступны сразу. Настройте модель для беседы."
        }
        if (screen == "conversation") return
        val box = spotlight(messages, "Чем помочь?", localIssue ?: hint)
        if (setup != null) box.addView(primary(setup) {
            if (mode == "pc") openPcSetup() else showSettings("connection")
        }, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(8) })
        box.addView(row(
            button("Который час") { send(labels.text("Который час")) },
            button("Открой TikTok") { send(labels.text("Открой TikTok")) },
        ), LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(8) })
    }

    private fun portrait(id: String, large: Boolean = false) = ImageView(this).apply {
        scaleType = ImageView.ScaleType.CENTER_CROP
        background = rounded(palette.tintedPanel(20))
        clipToOutline = true
        importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        setImageResource(R.drawable.ic_user_round)
        if (id != "imported") scope.launch {
            val portrait = withContext(Dispatchers.IO) {
                runCatching {
                    assets.open("mobile-portraits/$id.png").use { stream ->
                        android.graphics.BitmapFactory.decodeStream(stream, null, android.graphics.BitmapFactory.Options().apply {
                            inSampleSize = if (large) 1 else 2
                        })
                    }
                }.getOrNull()
            }
            if (portrait != null) {
                setImageBitmap(portrait)
                if (large && motionAllowed()) {
                    alpha = 0f
                    translationY = dp(8).toFloat()
                    animate().alpha(1f).translationY(0f).setDuration(320).start()
                }
            }
        }
    }

    private fun line(role: String, value: String): TextView {
        val own = role == "user"
        val name = labels.text(if (own) "Вы" else if (mode == "pc") "Помощник" else avatar.name)
        return text("", translate = false).apply {
            text = SpannableString("$name\n$value").apply {
                setSpan(ForegroundColorSpan(secondary), 0, name.length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
                setSpan(RelativeSizeSpan(.86f), 0, name.length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
                setSpan(StyleSpan(Typeface.BOLD), 0, name.length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
            }
            setPadding(dp(14), dp(10), dp(14), dp(12))
            background = rounded(if (own) palette.tintedPanel(34) else panel)
            setTextIsSelectable(true)
            messages.addView(this, LinearLayout.LayoutParams(-1, -2).apply {
                bottomMargin = dp(10)
                if (own) marginStart = dp(22) else marginEnd = dp(22)
            })
        }
    }
    private fun renderHistory() {
        if (!chatScreen()) return
        messages.removeAllViews()
        historyRead?.cancel()
        val channel = historyScope
        historyRead = scope.launch {
            try {
                val history = withContext(Dispatchers.IO) { db.recent(channel) }
                if (channel != historyScope || !chatScreen()) return@launch
                if (history.isEmpty()) emptyChat()
                else history.takeLast(if (screen == "conversation") 1 else history.size).forEach { line(it.role, it.text) }
                if (history.isNotEmpty()) scrollChat()
            } catch (error: CancellationException) { throw error }
            catch (error: Exception) { fail(error) }
        }
    }
    private fun scrollChat() {
        if (screen != "home" || messages.childCount == 0) return
        val current = timeline
        current.post { if (timeline === current && screen == "home") current.fullScroll(View.FOCUS_DOWN) }
    }
    private fun renderRemote() {
        if (!chatScreen() || mode != "pc") return
        messages.removeAllViews()
        val limit = if (screen == "conversation") 1 else 20
        for (i in maxOf(0, remoteMessages.length() - limit) until remoteMessages.length()) {
            val message = remoteMessages.optJSONObject(i) ?: continue
            line(message.optString("role"), message.optString("content"))
        }
        if (remoteMessages.length() == 0) emptyChat()
        else scrollChat()
    }
    private fun pcLinked() = vault.has("device", base)

    private fun deviceToken(url: String): String = chat.tokenFor(url).also {
        require(it.isNotEmpty()) { "Подключите компьютер заново" }
    }

    private fun openPcSetup() {
        pairReturn = screen
        manualPair = false
        openScreen("pair")
    }

    private fun selectMode(value: String) {
        if (mode == value) return
        stop(false)
        stopService(Intent(this, WakeService::class.java))
        prefs.edit().putString("mode", value).apply()
        applyTts()
        scope.launch { chat.closeLocal() }
    }

    private fun computerScreen() {
        val linked = pcLinked()
        if (!linked) {
            val connect = spotlight(body, "Подключение", "Откройте QR-код в разделе «Подключения → Телефон» на компьютере.")
            connect.addView(primary("Подключить компьютер") { openPcSetup() }.apply {
                leadingIcon(R.drawable.ic_scan_line, palette.accentInk, 20)
            }, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(12) })
            return
        }
        val link = card(body, "Подключение")
        val connection = text("Проверяю связь с ПК…", 15f)
        link.addView(connection.apply { setTextColor(secondary); accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE })
        link.addView(text(base, 13f, translate = false).apply { setTextColor(secondary); setTextIsSelectable(true) })
        link.addView(button("Настройки подключения") { openPcSetup() })
        if (mode != "pc") link.addView(button("Использовать модели этого ПК") {
            selectMode("pc")
            navigate("home")
        }, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(8) })
        routeRow(body, "Файлы", "Передача между телефоном и компьютером", R.drawable.ic_folder_open) { navigate("files") }
        routeRow(body, "Почта и календарь", "Подключённые аккаунты и события", R.drawable.ic_message_square_text) { navigate("personal") }


        val player = card(body, "Сейчас на ПК")
        val track = text("Проверяю связь с ПК…", 16f).apply { setTextColor(secondary) }
        player.addView(track)
        var source = ""
        var playing = false
        var live = false
        val prev = button("Назад") { deskAction("previous", source) }
        val play = button("Пуск") { deskAction(if (playing) "pause" else "play", source) }
        val next = button("Далее") { deskAction("next", source) }
        player.addView(row(prev, play, next))
        listOf(prev, play, next).forEach { it.isEnabled = false }

        val box = card(body, "Громкость ПК")
        val volume = text("Нет данных", 17f)
        box.addView(volume)
        var changed = false
        val slider = SeekBar(this).apply {
            max = 100
            progressTintList = ColorStateList.valueOf(accent)
            thumbTintList = ColorStateList.valueOf(accent)
            progressBackgroundTintList = ColorStateList.valueOf(withAlpha(secondary, 95))
            isEnabled = false
            contentDescription = labels.text("Громкость ПК")
        }
        box.addView(slider)
        val apply = button("Применить") { if (live) { changed = false; deskAction("volume", level = slider.progress) } }.apply { isEnabled = false }
        box.addView(apply)
        slider.setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onStartTrackingTouch(bar: SeekBar) {}
            override fun onStopTrackingTouch(bar: SeekBar) {}
            override fun onProgressChanged(bar: SeekBar, level: Int, fromUser: Boolean) {
                if (fromUser) { changed = true; volume.text = "$level%"; apply.isEnabled = live && !deskBusy }
            }
        })
        val stats = card(body, "Нагрузка")
        val usage = text("Нет данных", 16f).apply { setTextColor(secondary) }
        stats.addView(usage)
        deskRefresh = { data, error ->
            live = data != null
            connection.text = if (data != null) data.optString("name", "Jarvis") + " • " + labels.text("На связи")
                else labels.text(error ?: "Компьютер недоступен")
            connection.setTextColor(if (live) accent else secondary)
            val media = data?.optJSONObject("playing")
            source = media?.optString("source").orEmpty()
            playing = media?.optBoolean("playing") == true
            val title = listOf(media?.optString("title").orEmpty(), media?.optString("artist").orEmpty()).filter(String::isNotBlank).joinToString(" · ")
            track.text = if (media == null) labels.text(if (live) "Нет активного плеера" else "Нет данных")
                else title.ifBlank { media.optString("app").ifBlank { labels.text("Медиаплеер") } }
            play.text = labels.text(if (playing) "Пауза" else "Пуск")
            play.isEnabled = source.isNotBlank() && !deskBusy
            prev.isEnabled = play.isEnabled && media?.optBoolean("previous_enabled", true) == true
            next.isEnabled = play.isEnabled && media?.optBoolean("next_enabled", true) == true
            val level = data?.optInt("volume", -1) ?: -1
            slider.isEnabled = level in 0..100 && !deskBusy
            if (!changed && level in 0..100) slider.progress = level
            volume.text = if (level in 0..100) slider.progress.toString() + "%" else labels.text("Нет данных")
            apply.isEnabled = changed && slider.isEnabled
            val cpu = data?.optInt("cpu", -1) ?: -1
            val ram = data?.optInt("ram", -1) ?: -1
            usage.text = if (cpu in 0..100 && ram in 0..100)
                labels.text("Процессор") + " $cpu%   ·   " + labels.text("Память") + " $ram%" else labels.text("Нет данных")
        }
    }

    private fun personalScreen() {
        val connection = card(body, "Подключения с компьютера")
        connection.addView(text("Настройте Gmail, Почту Mail или Google Calendar в разделе «Подключения» на ПК и разрешите доступ с телефона.", 14f)
            .apply { setTextColor(secondary) })
        if (!pcLinked()) {
            connection.addView(button("Подключить компьютер") { openPcSetup() })
            return
        }
        if (!personal.secureLink()) {
            connection.addView(text("Почта и календарь доступны только через защищённое соединение с ПК (HTTPS).", 14f)
                .apply { setTextColor(secondary) })
            connection.addView(button("Настроить подключение к ПК") { openPcSetup() })
            return
        }
        connection.addView(checkbox().apply {
            text = labels.text("Уведомления о почте и событиях")
            isChecked = prefs.getBoolean(MobilePersonal.ALERTS, false)
            setOnCheckedChangeListener { _, enabled ->
                prefs.edit().putBoolean(MobilePersonal.ALERTS, enabled).apply()
                if (enabled && Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED)
                    requestDevicePermission(Manifest.permission.POST_NOTIFICATIONS, 13)
                personal.schedule()
                if (enabled) scope.launch { personal.pollNotices() }
            }
        })
        val actions = card(body, "Почта и календарь")
        val result = card(body, "Результат")
        var loading = false
        fun run(op: String, id: String = "", message: String = "", show: (JSONObject) -> Unit) {
            if (loading) return
            loading = true
            scope.launch {
                state("Загрузка…")
                try {
                    val response = personal.request(op, id, message)
                    if (screen == "personal" && result.isAttachedToWindow) { show(response); state("Готово") }
                } catch (error: CancellationException) { throw error }
                catch (error: Exception) {
                    if (result.isAttachedToWindow) state(error.message?.take(280) ?: "Данные недоступны. Проверьте подключение к ПК.")
                } finally { loading = false }
            }
        }
        fun openLetter(id: String) = run("read", id) { response ->
            val letter = response.optJSONObject("message") ?: return@run
            val letterId = letter.optString("id")
            result.removeAllViews()
            result.addView(text(letter.optString("subject"), 19f, translate = false))
            result.addView(text(letter.optString("sender"), 14f, translate = false).apply { setTextColor(secondary) })
            result.addView(text(letter.optString("body").ifBlank { labels.text("Текст письма недоступен.") }, 15f, translate = false)
                .apply { setTextIsSelectable(true) })
            val summary = text("", translate = false)
            result.addView(button("Кратко пересказать") { run("summary", letterId) { summary.text = it.optString("text") } })
            result.addView(summary)
            val instruction = field(result, "Что написать в ответе", "")
            val draft = EditText(this).apply { setTextColor(ink); background = rounded(this@MainActivity.background); setPadding(dp(10), dp(8), dp(10), dp(8)) }
            result.addView(button("Подготовить черновик") { run("draft", letterId, instruction.text.toString().take(800)) { draft.setText(it.optString("text")) } })
            result.addView(draft)
            result.addView(button("Скопировать черновик") {
                if (draft.text.isNotBlank()) {
                    getSystemService(android.content.ClipboardManager::class.java).setPrimaryClip(
                        android.content.ClipData.newPlainText(labels.text("Черновик ответа"), draft.text),
                    )
                    state("Скопировано")
                }
            })
        }
        actions.addView(button("Проверить почту") { run("mail") { response ->
            result.removeAllViews()
            result.addView(text(labels.text("Непрочитанных писем") + " · " + response.optInt("unread"), 17f, translate = false))
            MobilePersonal.items(response, "messages").forEach { letter ->
                result.addView(button("${letter.optString("subject")} · ${letter.optString("sender")}", translate = false) { openLetter(letter.optString("id")) })
            }
        } })
        actions.addView(button("Последнее письмо") { openLetter("") })
        actions.addView(button("События на неделю") { run("calendar") { response ->
            result.removeAllViews()
            val events = MobilePersonal.items(response, "events")
            if (events.isEmpty()) result.addView(text("На ближайшую неделю событий нет."))
            events.forEach { event ->
                result.addView(text(event.optString("title"), 17f, translate = false).apply { setTypeface(null, Typeface.BOLD) })
                result.addView(text(personal.eventTime(event), 14f, translate = false).apply { setTextColor(secondary) })
                val tip = event.optString("tip")
                if (tip.isNotBlank()) result.addView(text(tip, 14f))
            }
        } })
    }

    private fun startDeskPolling() {
        deskPoll?.cancel()
        if (!started || screen != "pc" || deskRefresh == null || base.isBlank()) return
        val url = base; val localNetwork = lan
        deskPoll = scope.launch {
            val token = withContext(Dispatchers.IO) { chat.tokenFor(url) }
            if (token.isBlank()) {
                deskRefresh?.invoke(null, "Подключите компьютер заново")
                return@launch
            }
            while (isActive && screen == "pc") {
                if (!deskBusy) {
                    try {
                        val result = withContext(Dispatchers.IO) { pc.json(url, "/api/desk", token, lan = localNetwork) }
                        if (isActive && !deskBusy) deskRefresh?.invoke(result, null)
                    } catch (error: CancellationException) { throw error }
                    catch (error: Exception) { deskRefresh?.invoke(null, error.message?.take(100)) }
                }
                delay(5000)
            }
        }
    }

    private fun deskAction(action: String, source: String = "", level: Int = 0) {
        if (deskBusy || !pcLinked()) return
        deskBusy = true
        deskPoll?.cancel()
        val url = base; val localNetwork = lan
        scope.launch {
            try {
                val payload = JSONObject().put("action", action).put("source", source).put("volume", level)
                    .put("request_id", UUID.randomUUID().toString())
                val result = withContext(Dispatchers.IO) { pc.json(url, "/api/desk", deviceToken(url), payload, localNetwork) }
                if (!result.optBoolean("ok")) state("ПК не подтвердил действие")
            } catch (error: CancellationException) { throw error }
            catch (error: Exception) { fail(error) }
            finally { deskBusy = false; if (screen == "pc") startDeskPolling() }
        }
    }

    private fun filesScreen() {
        val link = card(body, "Обмен с компьютером")
        link.addView(text("Только папки обмена Jarvis. Файлы до 16 МБ не запускаются автоматически.", 14f).apply { setTextColor(secondary) })
        if (!pcLinked()) {
            link.addView(button("Подключить компьютер") { openPcSetup() })
            return
        }
        fileStatus = text("", 14f).apply { accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE; setTextColor(secondary) }
        link.addView(fileStatus)
        fileReady = false
        fileSend = button("Выбрать файл и отправить") {
            if (fileReady && fileTransfer == null) startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                type = "*/*"; addCategory(Intent.CATEGORY_OPENABLE)
            }, 16)
        }.apply { isEnabled = false }
        link.addView(fileSend)
        link.addView(button("Обновить список") { fileResult = false; loadFiles() })
        val downloads = card(body, "Файлы с ПК")
        downloads.addView(text("На компьютере положите нужные файлы в data/phone-files/outbox.", 13f).apply { setTextColor(secondary) })
        fileRows = column()
        downloads.addView(fileRows)
        updateFileUi()
        loadFiles()
    }

    private fun updateFileUi() {
        fileStatus?.text = labels.text(fileState.ifBlank { "Проверяю связь с ПК…" })
        fileSend?.isEnabled = fileReady && fileTransfer == null
    }

    private fun loadFiles() {
        if (screen != "files" || !pcLinked()) return
        val rows = fileRows ?: return
        val url = base; val localNetwork = lan
        fileListJob?.cancel()
        if (fileTransfer == null && !fileResult) fileState = "Проверяю связь с ПК…"
        updateFileUi()
        fileListJob = scope.launch {
            try {
                val result = withContext(Dispatchers.IO) {
                    val token = deviceToken(url)
                    val options = pc.json(url, "/api/capabilities", token, lan = localNetwork).optJSONArray("features")
                    if (options == null || (0 until options.length()).none { options.optString(it) == "phone_files" }) null
                    else pc.json(url, "/api/files", token, lan = localNetwork).optJSONArray("files")
                }
                if (!isActive || rows !== fileRows) return@launch
                rows.removeAllViews()
                fileReady = result != null
                if (result == null) {
                    rows.addView(text("Включите «Обмен файлами с телефоном» в «Подключения → Телефон» на ПК или обновите Jarvis.", 14f))
                } else if (result.length() == 0) rows.addView(text("Пока нет доступных файлов.", 14f))
                else for (i in 0 until minOf(result.length(), 100)) {
                    val item = result.optJSONObject(i) ?: continue
                    val name = item.optString("name")
                    val id = item.optString("id")
                    if (name.isBlank() || !Regex("[a-f0-9]{64}").matches(id)) continue
                    val bytes = item.optLong("bytes")
                    val detail = android.text.format.Formatter.formatShortFileSize(this@MainActivity, bytes)
                    rows.addView(button("$name · $detail", translate = false) {
                        if (fileTransfer == null) {
                            selectedDownload = id
                            startActivityForResult(Intent(Intent.ACTION_CREATE_DOCUMENT).apply {
                                type = android.webkit.MimeTypeMap.getSingleton()
                                    .getMimeTypeFromExtension(name.substringAfterLast('.', "").lowercase(Locale.ROOT))
                                    ?: "application/octet-stream"
                                addCategory(Intent.CATEGORY_OPENABLE)
                                putExtra(Intent.EXTRA_TITLE, name)
                            }, 17)
                        }
                    })
                }
                if (fileTransfer == null && (!fileResult || !fileReady)) fileState = if (fileReady) "Обмен готов" else "Обмен выключен на ПК"
            } catch (error: CancellationException) { throw error }
            catch (error: Exception) {
                if (rows === fileRows) {
                    fileReady = false
                    rows.removeAllViews()
                    fileState = error.message?.take(160) ?: "Не удалось получить файлы с ПК"
                }
            } finally { if (rows === fileRows) updateFileUi() }
        }
    }

    private fun transferFile(uri: Uri, download: String?) {
        if (!pcLinked() || fileTransfer != null) return
        val url = base; val localNetwork = lan
        fileResult = true
        fileState = if (download == null) "Отправляю файл…" else "Скачиваю файл…"
        fileTransfer = scope.launch(start = CoroutineStart.LAZY) {
            try {
                val name = runInterruptible(Dispatchers.IO) {
                    val token = deviceToken(url)
                    if (download == null) phoneFiles.upload(url, token, localNetwork, uri).optString("name")
                    else { phoneFiles.download(url, token, localNetwork, download, uri); "" }
                }
                fileState = if (download != null) "Файл сохранён на телефоне"
                    else labels.text("Отправлено на ПК") + ": " + name
            } catch (error: CancellationException) { throw error }
            catch (error: Exception) { fileState = error.message?.take(160) ?: "Не удалось передать файл" }
            finally { fileTransfer = null; updateFileUi() }
        }
        updateFileUi()
        fileTransfer?.start()
    }

    private fun commands() {
        val phone = card(body, "Действия на телефоне")
        phone.addView(text("Попросите открыть приложение, изменить громкость или яркость. Wi-Fi и Bluetooth открывают системное управление.", 14f))
        phone.addView(row(
            button("Громкость 50") { runPhoneCommand("Громкость 50") },
            button("Открой TikTok") { runPhoneCommand("Открой TikTok") },
        ))
        phone.addView(row(
            button("Открой YouTube") { runPhoneCommand("Открой YouTube") },
            button("Открой Telegram") { runPhoneCommand("Открой Telegram") },
        ))
        routeRow(body, "Голос в TikTok", "Листайте ленту без касаний", R.drawable.ic_video) { navigate("tiktok") }
        val box = card(body, if (mode == "pc") "Сценарии компьютера" else "Что можно сказать")
        if (mode == "pc") {
            scenarioRows = column().also { rows -> box.addView(rows); renderScenarios(rows) }
        } else listOf("Который час", "Какая сегодня дата", "Что ты помнишь").forEach { phrase ->
            box.addView(button(phrase) { runPhoneCommand(phrase) })
        }
    }

    private fun videoControls() {
        val active = WakeService.status.value.isNotBlank()
        val ready = TikTokVoiceService.ready()
        val speech = models.wake.isDirectory
        val guide = spotlight(body, "Лента без рук", "Скажите «Дальше» или «Назад». Чтобы выйти, скажите «Стоп».")
        guide.addView(text("Короткие команды работают только в открытой ленте. Через 2 минуты без команд режим завершится. Максимум — 10 минут.", 14f).apply { setTextColor(secondary) })
        if (active) guide.addView(button("Остановить фоновый микрофон") {
            stopService(Intent(this, WakeService::class.java))
        })
        routeRow(body, "1. Пакет речи", if (speech) "Пакет речи готов." else "Выберите язык и скачайте пакет для работы без сети",
            R.drawable.ic_mic) { showSettings("voice") }
        routeRow(body, "2. Управление TikTok", if (ready) "Управление TikTok включено" else "Разрешить управление TikTok",
            R.drawable.ic_video) { showTikTokPermission() }
        val session = card(body, "3. Фоновый микрофон")
        session.addView(text("Включите управление, затем откройте TikTok. Разрешения на микрофон и уведомления запрашиваются при запуске.", 14f).apply { setTextColor(secondary) })
        session.addView(primary(if (WakeService.status.value == WakeService.HANDS_FREE) "Управление TikTok включено"
            else "Включить непрерывное управление") { allowMicrophone("continuous") }.apply {
            isEnabled = speech && ready && WakeService.status.value != WakeService.HANDS_FREE
        })
        session.addView(button("Открой TikTok") {
            scope.launch {
                val result = deviceActions.perform(DeviceCommand.OpenApp("tiktok"))
                if (screen == "tiktok") state(result)
            }
        })
        session.addView(text("«Дальше», «лайк», «в избранное», «поделись» или «репост». Команды работают в открытой ленте TikTok.", 14f).apply { setTextColor(secondary) })
    }

    private fun runPhoneCommand(phrase: String) {
        // A shortcut should not consume a draft typed in the chat.
        pcTask = false
        navigate("home")
        val pending = input.text.toString()
        send(labels.text(phrase))
        if (pending.isNotBlank()) {
            draft = pending
            input.setText(pending)
            input.setSelection(pending.length)
        }
    }

    private fun renderScenarios(rows: LinearLayout) {
        rows.removeAllViews()
        if (scenarios.length() == 0) {
            rows.addView(text(if (pcLinked()) "Готовые сценарии появятся здесь после синхронизации с ПК."
                else "Подключите ПК. Здесь появятся сценарии с запуском кнопкой.", 14f).apply { setTextColor(secondary) })
        }
        for (i in 0 until scenarios.length()) {
                val item = scenarios.getJSONObject(i)
            val name = item.getString("name")
            val confirmation = item.optString("confirm")
            rows.addView(button(name, translate = false) {
                val execute = { pcPost("/api/run", JSONObject()
                    .put("scenario", item.getString("id")).put("confirmed", confirmation.isNotBlank())) }
                if (confirmation.isBlank()) execute()
                else AlertDialog.Builder(this).setTitle(name).setMessage(confirmation)
                    .setPositiveButton(labels.text("Выполнить")) { _, _ -> execute() }
                    .setNegativeButton(labels.text("Отмена"), null).show()
            }, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(6) })
        }
    }

    private fun character() {
        val pages = listOf("scene" to "Сцена", "catalog" to "Каталог", "behavior" to "Поведение")
        body.addView(row(*pages.map { (key, name) ->
            button(name) {
                if (key != avatarPage) {
                    avatarPage = key
                    build()
                    if (motionAllowed()) {
                        body.alpha = .65f
                        body.animate().alpha(1f).setDuration(160).start()
                    }
                }
            }.apply { selectedStyle(avatarPage == key) }
        }.toTypedArray()), LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(12) })
        when (avatarPage) {
            "catalog" -> avatarCatalog()
            "behavior" -> avatarBehavior()
            else -> avatarScene()
        }
    }

    private fun avatarScene() {
        val preview = CompanionStage(this, palette).apply {
            render(labels.text("Проведите, чтобы повернуть модель. Нажмите, чтобы она помахала."), false)
        }
        stage = preview
        body.addView(preview, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(12) })
        val heart = button("Показать сердечко") { preview.motion("heart") }.apply {
            isEnabled = avatar.animations && ValueAnimator.areAnimatorsEnabled()
        }
        val gestures = button("Другие жесты") {
            val motions = listOf("heart-cheek" to "Сердечко у щеки", "heart-send" to "Послать сердечко",
                "wave" to "Помахать правой рукой", "wave-left" to "Помахать левой рукой",
                "wave-high" to "Помахать над головой", "wave-both" to "Помахать двумя руками", "hem" to "Жест у края наряда")
            AlertDialog.Builder(this).setTitle("OpenANI-1")
                .setItems(motions.map { labels.text(it.second) }.toTypedArray()) { _, index ->
                    preview.motion("openani-" + motions[index].first)
                }.show()
        }.apply { isEnabled = avatar.animations && ValueAnimator.areAnimatorsEnabled() }
        body.addView(row(heart, gestures), LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(12) })
        body.addView(primary("Разговор с 3D-персонажем") { navigate("conversation") },
            LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(10) })
        routeRow(body, "Поверх приложений", "Персонаж и фоновый микрофон", R.drawable.ic_user_round) {
            avatarPage = "behavior"
            build()
        }
    }

    private fun avatarCatalog() {
        val choices = card(body, "Модель")
        val preset = row()
        for ((key, title) in listOf("yuki" to "Юки", "manju" to "Мандзю")) {
            preset.addView(button(title) { if (avatar.selected != key) { avatar.select(key); build() } }.apply {
                selectedStyle(avatar.selected == key)
            }, LinearLayout.LayoutParams(0, -2, 1f).apply { marginEnd = dp(5) })
        }
        choices.addView(preset)
        if (avatar.imported.isFile) choices.addView(button("Свой персонаж") { if (avatar.selected != "imported") { avatar.select("imported"); build() } }.apply {
            selectedStyle(avatar.selected == "imported")
        })
        choices.addView(button("Импортировать VRM") {
            startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT).setType("*/*").addCategory(Intent.CATEGORY_OPENABLE), 12)
        })
        choices.addView(text("Юки © pixiv Inc. · Мандзю © MinaraiNyanko", 12f, translate = false).apply { setTextColor(secondary) })
        val catalog = card(body, "Каталог 3D-персонажей")
        for (model in avatar.catalog) {
            val installed = avatar.modelFile(model.id)?.isFile == true
            val profile = LinearLayout(this).apply { gravity = android.view.Gravity.CENTER_VERTICAL }
            profile.addView(portrait(model.id), LinearLayout.LayoutParams(dp(72), dp(72)))
            val size = android.text.format.Formatter.formatShortFileSize(this, model.bytes)
            profile.addView(column().apply {
                addView(text(model.name, 17f).apply { setTypeface(null, Typeface.BOLD) })
                addView(text("${model.author} · $size", 13f, translate = false).apply { setTextColor(secondary) })
            }, LinearLayout.LayoutParams(0, -2, 1f).apply { marginStart = dp(12) })
            catalog.addView(profile, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(14); bottomMargin = dp(8) })
            catalog.addView(button(when {
                avatar.selected == model.id -> "Выбран"
                installed -> "Выбрать"
                avatarDownloadId == model.id -> "Отменить загрузку"
                else -> "Скачать"
            }) {
                when {
                    installed -> { avatar.select(model.id); build() }
                    avatarDownloadId == model.id -> avatarDownload?.cancel()
                    else -> downloadAvatar(model)
                }
            }.apply {
                isEnabled = avatar.selected != model.id && (avatarDownloadId == null || avatarDownloadId == model.id)
                contentDescription = "${text} ${labels.text(model.name)}"
            })
            if (avatarStatusModel == model.id && avatarDownloadMessage.isNotBlank()) {
                avatarDownloadStatus = text(avatarDownloadMessage, 13f, translate = false).apply {
                    setTextColor(secondary)
                    accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
                }.also(catalog::addView)
            }
        }
    }

    private fun avatarBehavior() {
        val session = card(body, "Поверх приложений")
        session.addView(text("Для голосового вызова нужен фоновый микрофон. Сеанс с персонажем длится до остановки в уведомлении.", 14f).apply { setTextColor(secondary) })
        session.addView(overlayToggle())
        session.addView(primary("Запустить персонажа поверх приложений") { allowMicrophone("screen") })
        session.addView(text("Перетащите персонажа, чтобы переместить его. Нажмите для жеста или удерживайте, чтобы скрыть. Завершить сеанс можно в уведомлении.", 13f).apply { setTextColor(secondary) })
        val behavior = card(body, "Анимации и окно")
        behavior.addView(checkbox().apply {
            text = labels.text("Экономить заряд")
            isChecked = prefs.getBoolean(CompanionOverlay.ECO, false)
            setOnCheckedChangeListener { _, enabled -> prefs.edit().putBoolean(CompanionOverlay.ECO, enabled).apply(); build() }
        })
        behavior.addView(text("В покое 3D-сцена засыпает, прогулки приостанавливаются. В режиме энергосбережения Android это происходит автоматически.", 13f).apply { setTextColor(secondary) })
        behavior.addView(checkbox().apply {
            text = labels.text("Анимации персонажа"); setTextColor(ink)
            isChecked = avatar.animations
            setOnCheckedChangeListener { _, enabled ->
                prefs.edit().putBoolean("mobile_avatar_motion", enabled).apply()
                build()
            }
        })
        behavior.addView(checkbox().apply {
            text = labels.text("Инерция и реакция на касание"); setTextColor(ink)
            isChecked = avatar.physics
            setOnCheckedChangeListener { _, enabled ->
                prefs.edit().putBoolean("mobile_avatar_physics", enabled).apply()
                build()
            }
        })
        behavior.addView(checkbox().apply {
            text = labels.text("Гулять по экрану в режиме ожидания")
            isEnabled = !CompanionOverlay.economy(context) && avatar.animations
            isChecked = isEnabled && prefs.getBoolean(CompanionOverlay.ROAM, false)
            setOnCheckedChangeListener { _, enabled -> prefs.edit().putBoolean(CompanionOverlay.ROAM, enabled).apply() }
        })
    }

    private fun downloadAvatar(model: CatalogAvatar) {
        if (avatarDownloadId != null) return
        avatarDownloadId = model.id
        avatarStatusModel = model.id
        avatarDownloadMessage = labels.text("Загрузка…")
        avatarDownload = scope.launch(start = CoroutineStart.LAZY) {
            try {
                runInterruptible(Dispatchers.IO) {
                    var displayed = -10
                    avatar.download(model) { transferred ->
                        val percent = (transferred * 100 / model.bytes).toInt()
                        if (percent >= displayed + 10) {
                            displayed = percent
                            runOnUiThread {
                                if (avatarDownloadId == model.id && !isDestroyed) {
                                    avatarDownloadMessage = "${labels.text("Загрузка…")} $percent%"
                                    avatarDownloadStatus?.text = avatarDownloadMessage
                                }
                            }
                        }
                    }
                }
                avatar.select(model.id)
                avatarDownloadMessage = labels.text("Персонаж скачан")
            } catch (_: CancellationException) {
                avatarDownloadMessage = labels.text("Загрузка отменена.")
            } catch (error: Exception) {
                avatarDownloadMessage = error.message ?: labels.text("Не удалось скачать VRM.")
                if (!isFinishing && !isDestroyed && screen == "character") {
                    android.widget.Toast.makeText(this@MainActivity, avatarDownloadMessage, android.widget.Toast.LENGTH_LONG).show()
                }
            } finally {
                avatarDownloadId = null
                avatarDownload = null
                if (!isFinishing && !isDestroyed && screen in setOf("start", "character")) build()
            }
        }
        avatarDownload?.start()
        build()
    }

    private fun overlayToggle() = checkbox().apply {
        text = labels.text("Показывать персонажа поверх приложений")
        setTextColor(ink)
        isChecked = prefs.getBoolean(CompanionOverlay.PREFERENCE, false)
        setOnCheckedChangeListener { _, enabled ->
            prefs.edit().putBoolean(CompanionOverlay.PREFERENCE, enabled).apply()
            if (enabled && !Settings.canDrawOverlays(this@MainActivity)) {
                openPermissionSettings(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName")))
            }
            updateWakeUi()
        }
    }
    private fun settings() {
        if (settingsSection == "overview") {
            routeRow(body, "Модели и режим", modeTitle(), R.drawable.ic_terminal) { showSettings("connection") }
            routeRow(body, "Голос и разрешения",
                if (WakeService.status.value.isBlank()) "Фоновый микрофон выключен" else "Фоновый микрофон включён",
                R.drawable.ic_mic) { showSettings("voice") }
            routeRow(body, "Персонаж", "3D-модель и показ поверх приложений", R.drawable.ic_user_round) { navigate("character") }
            routeRow(body, "Оформление", palette.art.title, R.drawable.ic_settings_2) { showSettings("appearance") }
            routeRow(body, "Данные и проект", "История, память и ссылки", R.drawable.ic_folder_open) { showSettings("data") }
        }
        if (downloadState.isNotBlank()) {
            val transfers = card(body, "Загрузки")
            downloadLabel = text(downloadState, 14f).apply { accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE }
            transfers.addView(downloadLabel)
            if (downloadJob?.isActive == true) {
                downloadProgress = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
                    max = 100
                    progressTintList = ColorStateList.valueOf(accent)
                    progressBackgroundTintList = ColorStateList.valueOf(withAlpha(secondary, 95))
                }
                transfers.addView(downloadProgress)
                transfers.addView(button("Отменить загрузку") { downloadJob?.cancel() })
            }
        }
        when (settingsSection) {
            "overview" -> return
            "voice" -> { voiceSettings(); return }
            "appearance", "app" -> { appearanceSettings(); return }
            "data" -> { dataSettings(); return }
        }
        val general = card(body, "Режим помощника")
        val localIssue = models.localIssue()
        val modeNames = listOf("pc" to "Мой компьютер", "cloud" to "Облако", "local" to "На устройстве")
            .filter { (id, _) -> id != "local" || localIssue == null || mode == "local" }
        val ids = modeNames.map { it.first }
        val modes = modeNames.map { labels.text(it.second) }
        val select = choice("Режим помощника", modes, ids.indexOf(mode).coerceAtLeast(0))
        general.addView(select)
        select.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onNothingSelected(parent: AdapterView<*>?) {}
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, position: Int, id: Long) {
                if (mode != ids[position]) {
                    selectMode(ids[position])
                    statusText = ""
                    build()
                    startPolling()
                }
            }
        }
        if (localIssue != null && mode != "local") general.addView(text(localIssue, 14f).apply { setTextColor(secondary) })
        if (mode == "pc") {
            routeRow(body, if (pcLinked()) "Настройки подключения" else "Подключить по QR",
                if (pcLinked()) "Компьютер подключён" else "Подключите телефон по QR-коду", R.drawable.ic_monitor) { openPcSetup() }
        } else if (mode == "cloud") {
            cloudSettings()
        } else {
            val device = card(body, "Локальная модель")
            if (localIssue == null) {
                device.addView(text("Qwen3 0.6B · 347 МБ. Подходит для коротких ответов. После загрузки работает без интернета.", 14f))
                if (models.local.isFile || models.imported.isFile) {
                    val imported = models.imported.isFile && !prefs.getBoolean("prefer_downloaded_model", false)
                    device.addView(text(if (imported) "Активна импортированная модель" else "Активна Qwen3 0.6B", 14f).apply { setTextColor(accent) })
                }
                if (!models.local.isFile) device.addView(button("Скачать Qwen3 0.6B") { download(false) }.apply { isEnabled = !transferInProgress })
                if (models.local.isFile && models.imported.isFile) device.addView(row(
                    button("Использовать Qwen3") { chooseModel(true) },
                    button("Использовать импортированную") { chooseModel(false) },
                ))
                device.addView(button("Импортировать .litertlm") {
                    if (!transferInProgress) startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                        type = "*/*"; addCategory(Intent.CATEGORY_OPENABLE)
                    }, 8)
                }.apply { isEnabled = !transferInProgress })
            } else {
                device.addView(text(localIssue, 14f))
            }
        }
    }

    private fun settingsTitle() = when (settingsSection) {
        "connection" -> "Модели и режим"
        "voice" -> "Голос и разрешения"
        "appearance", "app" -> "Оформление"
        "data" -> "Данные и проект"
        else -> "Настройки"
    }

    private fun modeTitle() = when (mode) {
        "pc" -> "Мой компьютер"
        "cloud" -> "Облако"
        else -> "На устройстве"
    }

    private fun showSettings(section: String) {
        if (screen != "settings" && screen != "pair") settingsOrigin = screen
        settingsSection = section
        openScreen("settings")
    }

    private fun appearanceSettings() {
        val appearance = card(body, "Тема")
        appearance.addView(row(*MobileThemeArt.entries.map { art ->
            val sample = MobileAppearance.read(this, art.id)
            button(art.title) { appearancePreference("theme", art.id) }.apply {
                isSelected = palette.art == art
                background = ripple(sample.surface(dp(18).toFloat(), dp(if (isSelected) 2 else 1), isSelected), sample.accent)
                setTextColor(sample.ink)
                setTypeface(null, if (isSelected) Typeface.BOLD else Typeface.NORMAL)
                setPadding(dp(8), dp(10), dp(8), dp(10))
                val preview = sample.swatch(dp(5).toFloat(), dp(1)).apply {
                    setBounds(0, 0, dp(36), dp(21))
                }
                setCompoundDrawablesRelative(null, preview, null, null)
                compoundDrawablePadding = dp(7)
            }
        }.toTypedArray()))
        if (palette.art == MobileThemeArt.CLASSIC) {
            appearance.addView(text("Цвет акцента", 14f))
            val chosen = MobileAccent.fromPreference(prefs.getString("theme_accent", null)).id
            for (pair in MobileAccent.entries.chunked(2)) appearance.addView(row(*pair.map { tone ->
                button(tone.title) { appearancePreference("theme_accent", tone.id) }.apply {
                    selectedStyle(chosen == tone.id)
                    val dot = GradientDrawable().apply {
                        shape = GradientDrawable.OVAL
                        setColor(tone.brightColor())
                        setBounds(0, 0, dp(11), dp(11))
                    }
                    setCompoundDrawablesRelative(dot, null, null, null)
                    compoundDrawablePadding = dp(6)
                }
            }.toTypedArray()))
        }
        card(body, "Язык интерфейса").addView(languageChoice())
    }

    private fun dataSettings() {
        val memory = card(body, "Память телефона")
        db.facts().forEach { (id, fact) ->
            memory.addView(text(fact, 13f, translate = false))
            memory.addView(button("Забыть этот факт") {
                AlertDialog.Builder(this).setMessage(fact)
                    .setPositiveButton(labels.text("Забыть")) { _, _ -> db.forget(id); build() }
                    .setNegativeButton(labels.text("Отмена"), null).show()
            })
        }
        memory.addView(button("Очистить текущий разговор") {
            AlertDialog.Builder(this).setMessage(labels.text("Удалить разговор этого режима с телефона? Память ПК не изменится."))
                .setPositiveButton(labels.text("Удалить")) { _, _ -> db.clear(historyScope); state("Разговор удалён") }
                .setNegativeButton(labels.text("Отмена"), null).show()
        })
        val community = card(body, "Проект")
        community.addView(row(
            button("Telegram") { openProjectLink("https://t.me/+tqB8b6h4JbYwZWVi") },
            button("Поддержать проект") { openProjectLink("https://t.me/itshelter_bot?start=donate") },
        ))
    }

    private fun appearancePreference(key: String, value: String) {
        val offset = timeline.scrollY
        prefs.edit().putString(key, value).apply()
        build()
        val scroll = timeline
        scroll.post { scroll.scrollTo(0, offset) }
    }

    private fun openProjectLink(url: String) {
        try {
            startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
        } catch (_: ActivityNotFoundException) {
            state("Не удалось открыть ссылку.")
        }
    }

    private fun languageChoice() = row(
        button("Русский") { changeLanguage("ru") },
        button("English") { changeLanguage("en") },
    )

    private fun changeLanguage(language: String) {
        if (labels.isEnglish == (language == "en")) return
        prefs.edit().putString("ui_language", language).apply()
        build()
    }

    private fun chooseModel(downloaded: Boolean) {
        stop(false)
        stopService(Intent(this, WakeService::class.java))
        prefs.edit().putBoolean("prefer_downloaded_model", downloaded).apply()
        scope.launch { chat.closeLocal() }
        build()
    }

    private fun voiceSettings() {
        val permissions = card(body, "Разрешения телефона")
        val micAllowed = checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
        permissions.addView(text(if (micAllowed) "Микрофон разрешён." else "Микрофон нужен для голосовых команд.", 14f))
        if (!micAllowed) permissions.addView(button("Разрешить микрофон") { allowMicrophone("permission") })
        if (!getSystemService(NotificationManager::class.java).areNotificationsEnabled()) {
            permissions.addView(text("Уведомление показывает, когда работает фоновый микрофон, и позволяет его выключить.", 14f))
            permissions.addView(button("Разрешить уведомления") {
                if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
                    voicePermissionAction = "permission_notification"
                    requestDevicePermission(Manifest.permission.POST_NOTIFICATIONS, 9)
                } else openNotificationSettings()
            })
        }
        val voice = card(body, "Голос и микрофон")
        voice.addView(checkbox().apply {
            text = labels.text("Озвучивать ответы на телефоне"); setTextColor(ink)
            isChecked = chat.speak
            setOnCheckedChangeListener { _, on ->
                prefs.edit().putBoolean("speak", on).apply()
                if (!on) { sound.stop(); tts?.stop() }
            }
        })
        if (mode == "pc") voice.addView(text("В режиме ПК используется голос персонажа, выбранный на компьютере.", 14f))
        else {
            val languages = listOf("ru-RU", "en-US")
            val select = choice("Язык системного голоса", listOf(labels.text("Русский голос"), "English voice"),
                languages.indexOf(chat.voiceLocale).coerceAtLeast(0))
            voice.addView(select)
            select.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
                override fun onNothingSelected(parent: AdapterView<*>?) = Unit
                override fun onItemSelected(parent: AdapterView<*>?, view: View?, position: Int, id: Long) {
                    if (chat.voiceLocale != languages[position]) { prefs.edit().putString("voice_locale", languages[position]).apply(); applyTts() }
                }
            }
            voice.addView(button("Проверить голос") { speak(if (chat.voiceLocale == "en-US") "I’m ready." else "Я готов помочь.", true) })
        }
        voice.addView(text("Фоновый режим"))
        voice.addView(overlayToggle())
        if (prefs.getBoolean(CompanionOverlay.PREFERENCE, false) && !Settings.canDrawOverlays(this)) {
            voice.addView(button("Разрешить показ поверх приложений") {
                openPermissionSettings(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName")))
            })
        }
        voice.addView(text("Персонаж появляется во время команды или непрерывного управления. Без разрешения Android остаётся уведомление.", 14f).apply { setTextColor(secondary) })
        val language = models.wakeLanguage
        voice.addView(text("Язык фонового распознавания", 14f))
        val recognition = choice("Язык фонового распознавания", WakeLanguage.entries.map { it.label }, language.ordinal)
        recognition.isEnabled = !transferInProgress
        voice.addView(recognition)
        recognition.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onNothingSelected(parent: AdapterView<*>?) = Unit
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, position: Int, id: Long) {
                val next = WakeLanguage.entries[position]
                if (next != models.wakeLanguage) {
                    stopService(Intent(this@MainActivity, WakeService::class.java))
                    prefs.edit().putString(WakeLanguage.PREFERENCE, next.locale).apply()
                    build()
                }
            }
        }
        val callHint = if (language == WakeLanguage.Russian) "Скажите «Слушай, помощник» или «Джарвис»."
            else "Скажите «Jarvis»."
        voice.addView(text(callHint, 14f).apply { setTextColor(secondary) })
        voice.addView(text("Дождитесь сигнала и произнесите просьбу. Запись обрабатывается на телефоне. Текст команды получает выбранный режим. Сеанс длится до 30 минут. Остановить его можно в уведомлении.", 14f).apply { setTextColor(secondary) })
        if (!models.wake.isDirectory) voice.addView(button(language.downloadLabel) { download(true) }.apply {
            isEnabled = !transferInProgress
        }) else {
            wakeButton = button("Включить фоновый микрофон") {
                if (WakeService.status.value.isNotBlank()) stopService(Intent(this, WakeService::class.java))
                else allowMicrophone("wake")
            }
            voice.addView(wakeButton)
        }
        wakeLabel = text("", 13f).apply { setTextColor(accent); accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE }
        voice.addView(wakeLabel)
        updateWakeUi()
    }

    private fun updateWakeUi() {
        val current = WakeService.status.value
        voiceSession?.apply {
            val stop = current.isNotBlank()
            text = labels.text(if (stop) "Остановить фоновый микрофон" else "Говорить")
            leadingIcon(if (stop) R.drawable.ic_square else R.drawable.ic_mic, palette.accentInk, 20)
        }
        wakeLabel?.apply {
            val overlayNeedsPermission = screen == "settings" && prefs.getBoolean(CompanionOverlay.PREFERENCE, false) &&
                !Settings.canDrawOverlays(this@MainActivity)
            text = labels.text(current.ifBlank { "Фоновый микрофон выключен" }) +
                if (overlayNeedsPermission) "\n" + labels.text("Разрешите показ поверх приложений в Android.") else ""
            visibility = if (current.isNotBlank() || screen == "settings") View.VISIBLE else View.GONE
        }
        wakeButton?.text = labels.text(if (current.isBlank()) "Включить фоновый микрофон" else "Остановить фоновый микрофон")
        updateStopAction()
    }

    private fun updateStopAction() {
        stopButton?.visibility = if (panelActive || WakeService.status.value.isNotBlank()) View.VISIBLE else View.GONE
    }

    private fun download(wake: Boolean) {
        if (transferInProgress) return
        val language = models.wakeLanguage
        downloadState = "Подготовка загрузки…"
        downloadJob = scope.launch(start = CoroutineStart.LAZY) {
            val transfer = coroutineContext.job
            val progress: (Int) -> Unit = { percent ->
                runOnUiThread {
                    if (downloadJob === transfer && transfer.isActive) {
                        downloadState = if (percent == 100) "Проверяю модель…" else "Загрузка · $percent%"
                        downloadLabel?.text = labels.text(downloadState)
                        downloadProgress?.progress = percent
                    }
                }
            }
            try {
                if (wake) models.downloadWake(language, progress)
                else {
                    stop(false)
                    stopService(Intent(this@MainActivity, WakeService::class.java))
                    chat.closeLocal()
                    models.downloadLocal(progress) { brain.validate(it.absolutePath, 1280) }
                    prefs.edit().putBoolean("prefer_downloaded_model", true).apply()
                }
                downloadState = if (wake) "Пакет речи готов." else "Модель загружена и проверена."
            } catch (error: CancellationException) {
                downloadState = "Загрузка отменена."
            } catch (error: Exception) {
                downloadState = error.message?.take(180) ?: "Загрузить модель не удалось."
            } finally {
                downloadJob = null
                if (!isFinishing && !isDestroyed && screen in setOf("settings", "tiktok")) build()
            }
        }
        downloadJob?.start()
        build()
    }

    private fun cloudSettings() {
        val service = card(body, "Облачная модель")
        val savedAddress = prefs.getString("cloud", "").orEmpty()
        val providers = linkedMapOf(
            "OpenAI" to "https://api.openai.com/v1",
            "OpenRouter" to "https://openrouter.ai/api/v1",
            "DeepSeek" to "https://api.deepseek.com/v1",
            "Dahl Inference" to "https://inference.dahl.global/v1",
            "Свой OpenAI-совместимый API" to ""
        )
        val start = if (savedAddress.isBlank()) 0 else providers.values.indexOf(savedAddress).let { if (it >= 0) it else providers.size - 1 }
        val selector = choice("Провайдер модели", providers.keys.map(labels::text), start)
        service.addView(selector)
        val endpoint = field(service, "Базовый адрес API", savedAddress.ifBlank { providers.values.first() })
        val key = field(service, "API-ключ", "", true)
        if (savedAddress.isNotBlank()) key.hint = labels.text("Оставьте пустым, чтобы сохранить прежний ключ")
        val model = field(service, "ID модели", prefs.getString("model", "").orEmpty())
        val allowCloudHttp = checkbox().apply {
            text = labels.text("Разрешить HTTP в доверенной домашней сети")
            isChecked = prefs.getBoolean("lan", false)
        }
        service.addView(allowCloudHttp)
        var current = start
        selector.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onNothingSelected(parent: AdapterView<*>?) {}
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, position: Int, id: Long) {
                if (position == current) return
                current = position
                endpoint.setText(providers.values.elementAt(position))
                key.setText("")
                key.hint = ""
                model.setText("")
            }
        }
        val browse = button("Выбрать модель с сервера") {}
        service.addView(browse)
        val lookup = text("", 13f).apply {
            setTextColor(secondary)
            visibility = View.GONE
            accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
        }
        service.addView(lookup)
        val save = primary("Сохранить подключение") {}
        service.addView(save, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(10) })
        browse.setOnClickListener {
            val raw = endpoint.text.toString()
            val entered = key.text.toString().trim()
            val lanAllowed = allowCloudHttp.isChecked
            fun currentForm() = browse.isAttachedToWindow && endpoint.text.toString() == raw &&
                key.text.toString().trim() == entered && allowCloudHttp.isChecked == lanAllowed && !savingCloud
            browse.isEnabled = false
            lookup.visibility = View.VISIBLE
            lookup.text = labels.text("Загружаю список моделей…")
            scope.launch {
                try {
                    val url = Endpoints.checked(raw, lanAllowed)
                    val ids = withContext(Dispatchers.IO) {
                        val secret = Endpoints.cloudKey(savedAddress, url, vault.get("cloud", savedAddress), entered)
                        val response = Transport().json(url, "/models", secret, lan = lanAllowed)
                        val data = response.optJSONArray("data") ?: JSONArray()
                        (0 until data.length()).mapNotNull { i ->
                            (data.optJSONObject(i)?.opt("id") as? String)?.trim()?.takeIf { it.length in 1..256 }
                        }.distinct().sortedWith(String.CASE_INSENSITIVE_ORDER)
                    }
                    if (!currentForm()) return@launch
                    require(ids.isNotEmpty()) { "Список недоступен. Введите ID модели вручную." }
                    val adapter = ArrayAdapter(this@MainActivity, android.R.layout.simple_list_item_1, ids.toMutableList())
                    val filter = EditText(this@MainActivity).apply {
                        hint = labels.text("Поиск по названию")
                        isSingleLine = true
                        addTextChangedListener(object : android.text.TextWatcher {
                            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
                            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {
                                val term = s.toString().trim()
                                adapter.setNotifyOnChange(false)
                                adapter.clear()
                                adapter.addAll(ids.filter { it.contains(term, ignoreCase = true) })
                                adapter.notifyDataSetChanged()
                            }
                            override fun afterTextChanged(s: android.text.Editable?) {}
                        })
                    }
                    val list = ListView(this@MainActivity).apply { this.adapter = adapter }
                    val layout = column().apply {
                        setPadding(dp(16), dp(8), dp(16), 0)
                        addView(filter)
                        addView(list, LinearLayout.LayoutParams(-1, dp(320)))
                    }
                    val dialog = AlertDialog.Builder(this@MainActivity).setTitle(labels.text("Выберите модель"))
                        .setView(layout).setNegativeButton(labels.text("Отмена"), null).show()
                    list.setOnItemClickListener { _, _, position, _ ->
                        if (currentForm()) model.setText(adapter.getItem(position))
                        dialog.dismiss()
                    }
                } catch (error: CancellationException) { throw error }
                catch (error: Exception) {
                    if (currentForm()) model.error = labels.text(error.message.orEmpty().take(180))
                } finally {
                    lookup.visibility = View.GONE
                    browse.isEnabled = true
                }
            }
        }
        save.setOnClickListener {
            if (savingCloud) return@setOnClickListener
            val allowHttp = allowCloudHttp.isChecked
            val rawUrl = endpoint.text.toString()
            val keyText = key.text.toString().trim()
            val modelId = model.text.toString().trim()
            val pcLan = lan
            savingCloud = true
            browse.isEnabled = false
            save.isEnabled = false
            scope.launch {
                try {
                    val url = Endpoints.checked(rawUrl, allowHttp)
                    require(modelId.isNotBlank()) { "Укажите API-ключ и ID модели" }
                    stop(false)
                    withContext(Dispatchers.IO) {
                        val previous = vault.get("cloud", savedAddress)
                        val secret = Endpoints.cloudKey(savedAddress, url, previous, keyText)
                        vault.set("cloud", secret, url)
                        prefs.edit().putString("cloud", url).putString("model", modelId)
                            .putBoolean("pc_lan", pcLan).putBoolean("lan", allowHttp).apply()
                    }
                    if (save.isAttachedToWindow) {
                        navigate("home")
                        state("Облачная модель настроена")
                    }
                } catch (error: CancellationException) { throw error }
                catch (error: Exception) { if (save.isAttachedToWindow) fail(error) }
                finally { savingCloud = false; save.isEnabled = true; browse.isEnabled = true }
            }
        }
    }

    private fun startPolling() {
        polling?.cancel()
        if (!started || (!chatScreen() && screen != "commands") || mode != "pc" || base.isEmpty()) return
        val url = base
        val localNetwork = lan
        polling = scope.launch {
            val token = withContext(Dispatchers.IO) { chat.tokenFor(url) }
            if (token.isEmpty()) {
                state("Подключите компьютер заново")
                return@launch
            }
            while (isActive && mode == "pc") {
                try {
                    val answer = withContext(Dispatchers.IO) { pc.json(url, "/api/state", token, lan = localNetwork) }
                    if (!isActive) break
                    val latestScenarios = answer.optJSONArray("scenarios") ?: JSONArray()
                    if (latestScenarios.toString() != scenarios.toString()) {
                        scenarios = latestScenarios
                        scenarioRows?.let(::renderScenarios)
                    }
                    val next = answer.optJSONArray("messages") ?: JSONArray()
                    if (next.toString() != remoteMessages.toString()) { remoteMessages = next; renderRemote() }
                    val speaking = answer.optBoolean("speaking")
                    val thinking = answer.optBoolean("thinking")
                    if (WakeService.status.value.isBlank() && panelPhase != "Слушаю") {
                        companion(if (speaking) "Отвечаю" else if (thinking) "Готовлю ответ" else "Готова помочь", speaking || thinking)
                    }
                    state(if (speaking) "ПК отвечает" else if (thinking) "ПК думает" else "Компьютер на связи")
                } catch (error: Exception) { if (isActive) state("Нет связи с ПК · ${error.message?.take(100)}") }
                delay(if (screen == "commands") 12_000L else 2500L)
            }
        }
    }
    private fun pcPost(path: String, body: JSONObject, audio: Boolean = false) {
        val request = UUID.randomUUID().toString()
        val url = base
        val localNetwork = lan
        val version = generation
        body.put("request_id", request)
        scope.launch { try {
            val token = withContext(Dispatchers.IO) { deviceToken(url) }
            if (url != base || version != generation) return@launch
            withContext(Dispatchers.IO) { pc.json(url, path, token, body, localNetwork) }
            if (url != base || version != generation || !started) return@launch
            if (audio) sound.play(url, token, request, localNetwork) { error -> runOnUiThread { state(error) } }
            state("Запрос принят компьютером")
        } catch (error: CancellationException) { throw error }
        catch (error: Exception) {
            if (version == generation && url == base) {
                if (path == "/api/ask") {
                    recoverQuestion(body.optString("text"))
                    companion("Готова помочь", false)
                }
                fail(error)
            }
        } }
    }
    private fun recoverQuestion(question: String) {
        if (chatScreen() && ::input.isInitialized && input.text.isEmpty()) {
            input.setText(question)
            input.setSelection(question.length)
        }
    }
    private fun stop(remote: Boolean = true) {
        speechId = null
        generation++; requestJob?.cancel(); chat.cancel(); sound.stop(); tts?.stop(); recognizer?.cancel()
        if (remote) stopService(Intent(this, WakeService::class.java))
        if (remote && mode == "pc" && base.isNotBlank()) pcPost("/api/interrupt", JSONObject())
        if (remote) state("Остановлено")
        companion("Готова помочь", false)
    }
    private fun send(raw: String) {
        val question = raw.trim()
        if (question.isEmpty()) return
        val selected = mode
        val short = models.local.isFile && (prefs.getBoolean("prefer_downloaded_model", false) || !models.imported.isFile)
        val limit = if (selected == "local") if (short) 900 else 4000 else 12000
        if (question.length > limit) { state("Фраза слишком длинная для выбранного режима: максимум $limit знаков"); return }
        input.setText("")
        draft = ""
        historyRead?.cancel()
        val device = if (selected == "pc" && pcTask) null else DeviceCommandParser.parse(question)
        if (device != null) {
            stop(false)
            when (device) {
                DeviceCommand.EnableHandsFree -> allowMicrophone("continuous")
                DeviceCommand.StopHandsFree -> stop()
                else -> requestJob = scope.launch {
                    val reply = labels.text(deviceActions.perform(device))
                    if (reply.isNotBlank()) {
                        state(reply)
                        if (selected == "pc") android.widget.Toast.makeText(this@MainActivity, reply, android.widget.Toast.LENGTH_LONG).show()
                        else {
                            val channel = historyScope
                            try {
                                withContext(Dispatchers.IO) { db.exchange(channel, question, reply) }
                                renderHistory()
                            } catch (cancel: CancellationException) { throw cancel }
                            catch (error: Exception) { fail(error) }
                        }
                        speak(reply)
                    }
                }
            }
            return
        }
        val personalOp = MobilePersonal.command(question)
        if (personalOp != null) {
            stop(false)
            companion("Готовлю ответ")
            val output = line("assistant", labels.text("Загрузка…"))
            scrollChat()
            requestJob = scope.launch {
                try {
                    val reply = personal.answer(personalOp)
                    output.text = reply
                    state("Готово")
                    speak(reply)
                } catch (error: CancellationException) { throw error }
                catch (error: Exception) {
                    output.text = error.message?.take(280) ?: labels.text("Данные недоступны. Проверьте подключение к ПК.")
                    companion("Готова помочь", false)
                }
            }
            return
        }
        stopService(Intent(this, WakeService::class.java))
        if (mode == "pc") {
            if (!pcLinked()) {
                if (!pcTask) {
                    val reply = localCommands.clock(question)
                    if (reply != null) {
                        state(reply)
                        speak(reply)
                        return
                    }
                }
                recoverQuestion(question)
                state("Сначала подключите ПК по QR или коду")
                return
            }
            companion("Готовлю ответ")
            val audio = prefs.getBoolean("speak", true)
            pcPost("/api/ask", JSONObject().put("text", question).put("audio", audio), audio)
            return
        }
        stop(false)
        companion("Готовлю ответ")
        val version = generation
        val channel = historyScope
        val output = if (screen == "conversation") {
            // Keep the active answer next to the character, even in a long chat.
            messages.removeAllViews()
            line("assistant", labels.text("Думаю…"))
        } else {
            if (messages.getChildAt(0) is LinearLayout) messages.removeAllViews()
            line("user", question)
            line("assistant", labels.text("Думаю…"))
        }
        scrollChat()
        requestJob = scope.launch { try {
            val local = withContext(Dispatchers.IO) { localCommands.answer(question) }
            if (local != null) {
                withContext(Dispatchers.IO) { db.exchange(channel, question, local) }
                output.text = labels.text(avatar.name) + "\n" + local
                state("Готово")
                speak(local)
                return@launch
            }
            state(if (selected == "local") "Модель думает на телефоне…" else "Обращаюсь к выбранному облаку…")
            val (context, facts) = withContext(Dispatchers.IO) {
                db.recent(channel, 12) to db.facts().joinToString("\n") { it.second }.take(if (selected == "local") 1500 else 3000)
            }
            val response = chat.reply(selected, question, context, facts) { partial ->
                runOnUiThread { if (version == generation && output.isAttachedToWindow) output.text = labels.text(avatar.name) + "\n" + partial }
            }
            ensureActive()
            if (version != generation) return@launch
            require(response.isNotBlank()) { "Модель не вернула текст" }
            withContext(Dispatchers.IO) { db.exchange(channel, question, response) }
            output.text = labels.text(avatar.name) + "\n" + response
            state("Готово")
            speak(response)
        } catch (error: Exception) { if (isActive && version == generation) {
            recoverQuestion(question)
            output.text = labels.text("Не удалось ответить: ${error.message?.take(240)}")
            companion("Готова помочь", false)
            fail(error)
        } } }
    }
    private fun applyTts() {
        ttsReady = tts?.configureVoice(chat.voiceLocale, mode == "local") == true
    }

    private fun speak(value: String, preview: Boolean = false) {
        if (!chat.speak && !preview) { companion("Готова помочь", false); return }
        val id = UUID.randomUUID().toString()
        speechId = id
        if (!ttsReady || tts?.speak(value.take(2000), TextToSpeech.QUEUE_FLUSH, null, id) != TextToSpeech.SUCCESS) {
            finishSpeech(id)
            state("Озвучка недоступна. Установите нужный голос в настройках Android.")
        }
    }
    private fun microphone() {
        if (WakeService.status.value.isNotBlank()) {
            stopService(Intent(this, WakeService::class.java))
            state("Фоновый микрофон выключается. Нажмите «Говорить» ещё раз.")
            return
        }
        allowMicrophone("single")
    }

    private fun pairScreen() {
        val computer = card(body, if (pcLinked()) "Заменить подключение" else "Новое подключение")
        computer.addView(text("На компьютере откройте «Подключения → Телефон → Показать QR и код».", 16f))
        computer.addView(text("Для подключения по домашней сети используйте один Wi-Fi или роутер.", 14f).apply {
            setTextColor(secondary)
        })
        computer.addView(primary("Сканировать QR с ПК") { openPairScanner() }.apply {
            leadingIcon(R.drawable.ic_scan_line, palette.accentInk, 20)
        }, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(12) })
        computer.addView(row(
            button("Открыть QR с фото") { openPairPhoto() },
            button("Вставить ссылку") {
                val clip = getSystemService(android.content.ClipboardManager::class.java).primaryClip
                val value = clip?.takeIf { it.itemCount == 1 }?.getItemAt(0)?.text?.toString()?.trim()
                if (value == null || PairingQr.parse(value) == null) state("Скопируйте ссылку под QR-кодом в Shelter на ПК.")
                else confirmPairQr(value)
            }
        ), LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(8) })
        val manual = column().apply { visibility = if (manualPair) View.VISIBLE else View.GONE }
        fun manualLabel() = if (manualPair) "Скрыть ручной ввод" else "Ввести адрес и код вручную"
        val manualToggle = button(manualLabel()) {}.apply {
            setOnClickListener {
                manualPair = !manualPair
                manual.visibility = if (manualPair) View.VISIBLE else View.GONE
                text = labels.text(manualLabel())
            }
        }
        computer.addView(manualToggle, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(8) })
        computer.addView(manual)
        val address = field(manual, "Адрес пульта ПК", base).apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            imeOptions = android.view.inputmethod.EditorInfo.IME_ACTION_NEXT
            hint = "192.168.1.10"
        }
        manual.addView(text("Домашний IP можно ввести без http:// и порта 8765. Для удалённого доступа укажите полный HTTPS-адрес.", 13f).apply { setTextColor(secondary) })
        val code = field(manual, "Одноразовый код из Джарвиса на ПК").apply {
            inputType = InputType.TYPE_CLASS_NUMBER
            filters = arrayOf(android.text.InputFilter.LengthFilter(6))
            imeOptions = android.view.inputmethod.EditorInfo.IME_ACTION_DONE
            hint = "000000"
        }
        val allowLan = checkbox().apply {
            text = labels.text("Разрешить HTTP в доверенной домашней сети")
            isChecked = lan
        }
        manual.addView(allowLan)
        address.nextFocusForwardId = code.id
        address.nextFocusDownId = code.id
        lateinit var pairButton: Button
        pairButton = button("Подключить по коду") {
            val digits = code.text.toString().trim()
            if (!Regex("[0-9]{6}").matches(digits)) {
                code.error = labels.text("Введите шесть цифр с экрана ПК.")
                return@button
            }
            val endpoint = runCatching { Endpoints.pairingAddress(address.text.toString(), allowLan.isChecked) }.getOrElse {
                address.error = labels.text(it.message.orEmpty())
                return@button
            }
            if (!pairButton.isEnabled || pairing) return@button
            pairButton.isEnabled = false
            getSystemService(android.view.inputmethod.InputMethodManager::class.java)?.hideSoftInputFromWindow(code.windowToken, 0)
            pairComputer(endpoint, digits, allowLan.isChecked) { success ->
                if (success) code.setText("")
                pairButton.isEnabled = true
            }
        }
        code.setOnEditorActionListener { _, action, _ ->
            if (action == android.view.inputmethod.EditorInfo.IME_ACTION_DONE) { pairButton.performClick(); true } else false
        }
        manual.addView(pairButton)
        if (pcLinked()) computer.addView(button("Забыть этот ПК") {
            if (pairing) return@button
            AlertDialog.Builder(this).setTitle(labels.text("Забыть этот ПК"))
                .setMessage(labels.text("Подключение удалится с телефона. Отозвать устройство можно и на ПК."))
                .setPositiveButton(labels.text("Забыть")) { _, _ ->
                    stop()
                    vault.clear("device")
                    prefs.edit().remove("pc").apply()
                    personal.schedule()
                    scenarios = JSONArray()
                    remoteMessages = JSONArray()
                    navigate("pc")
                    state("Подключение удалено с телефона. Отозвать устройство можно и на ПК.")
                }.setNegativeButton(labels.text("Отмена"), null).show()
        }, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(16) })
    }

    private fun pairingScreen() = screen == "pair"

    private fun openPairScanner() {
        if (!pairingScreen() || pairing) return
        if (!packageManager.hasSystemFeature(PackageManager.FEATURE_CAMERA_ANY)) {
            state("Камера недоступна. Откройте QR с фото или введите код.")
            return
        }
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            requestDevicePermission(Manifest.permission.CAMERA, cameraPairPermission)
            return
        }
        val scan = com.journeyapps.barcodescanner.ScanOptions().apply {
            setCaptureActivity(QrPairCaptureActivity::class.java)
            setDesiredBarcodeFormats(com.journeyapps.barcodescanner.ScanOptions.QR_CODE)
            setPrompt(labels.text("Наведите камеру на QR-код на экране Jarvis"))
            setBeepEnabled(false)
            setBarcodeImageEnabled(false)
            setOrientationLocked(false)
            setTimeout(60_000L)
        }
        runCatching {
            startActivityForResult(scan.createScanIntent(this), cameraPairResult)
        }.onFailure { state("Камера недоступна. Откройте QR с фото или введите код.") }
    }

    private fun openPairPhoto() {
        if (!pairingScreen() || pairing) return
        if (Build.VERSION.SDK_INT >= 33) {
            try {
                startActivityForResult(Intent(android.provider.MediaStore.ACTION_PICK_IMAGES).setType("image/*"), photoPairResult)
                return
            } catch (_: ActivityNotFoundException) {
                // Older vendor builds may not provide the system photo picker.
            }
        }
        runCatching {
            startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT).setType("image/*")
                .addCategory(Intent.CATEGORY_OPENABLE), photoPairResult)
        }.onFailure { state("Системный выбор фото недоступен. Введите код вручную.") }
    }

    private fun confirmPairQr(payload: String?) {
        if (!pairingScreen() || pairing || isFinishing || isDestroyed) return
        val qr = payload?.let(PairingQr::parse)
        if (qr == null) {
            state("Это не QR-код сопряжения Jarvis. Создайте новый на ПК или введите код.")
            return
        }
        val explanation = if (qr.lan)
            "HTTP не шифрует код и запросы. Подключайтесь только к своему ПК в доверенной сети."
        else "Подключайтесь только к своему компьютеру. Проверьте адрес на экране Jarvis."
        val message = buildString {
            append(qr.endpoint)
            append("\n\n")
            append(labels.text(explanation))
            if (pcLinked()) {
                append("\n\n")
                append(labels.text("Это заменит текущее подключение на телефоне."))
            }
        }
        AlertDialog.Builder(this).setTitle(labels.text("Подключить компьютер"))
            .setMessage(message)
            .setPositiveButton(labels.text(if (qr.lan) "Разрешить HTTP и подключить" else "Подключить")) { _, _ ->
                pairComputer(qr.endpoint, qr.code, qr.lan)
            }
            .setNegativeButton(labels.text("Отмена"), null).show()
    }

    private fun pairComputer(address: String, digits: String, localNetwork: Boolean,
                             onFinished: (Boolean) -> Unit = {}) {
        if (pairing || !pairingScreen()) { onFinished(false); return }
        pairing = true
        scope.launch {
            var success = false
            try {
                val url = Endpoints.checked(address, localNetwork)
                state("Подключаю компьютер…")
                val answer = withContext(Dispatchers.IO) {
                    pc.json(url, "/api/pair", body = JSONObject().put("code", digits).put("name", Build.MODEL), lan = localNetwork)
                }
                ensureActive()
                if (!pairingScreen()) return@launch
                val token = answer.getString("token")
                require(Regex("[A-Za-z0-9_-]{20,128}").matches(token))
                withContext(Dispatchers.IO) {
                    vault.set("device", token, url)
                    prefs.edit().putString("pc", url).putBoolean("pc_lan", localNetwork).apply()
                }
                scenarios = JSONArray()
                remoteMessages = JSONArray()
                personal.schedule()
                success = true
                if (!pairingScreen()) return@launch
                if (!prefs.contains("mode") && prefs.getString("cloud", "").isNullOrBlank()) selectMode("pc")
                navigate(if (mode == "pc") "home" else "pc")
                state("Компьютер подключён")
            } catch (error: CancellationException) {
                throw error
            } catch (error: Exception) {
                if (pairingScreen()) {
                    val detail = error.message.orEmpty().take(180)
                    state(labels.text("Не удалось подключиться. Проверьте сеть и обновите код на ПК.") +
                        if (detail.isBlank()) "" else "\n${labels.text(detail)}")
                }
            } finally {
                pairing = false
                onFinished(success)
            }
        }
    }

    private fun openPermissionSettings(intent: Intent) {
        refreshPermissionsOnResume = true
        runCatching { startActivity(intent) }.onFailure {
            refreshPermissionsOnResume = false
            state("Не удалось открыть настройки разрешений Android.")
        }
    }

    private fun openNotificationSettings() = openPermissionSettings(
        Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, packageName),
    )

    private fun showTikTokPermission() {
        AlertDialog.Builder(this).setTitle(labels.text("Голос в TikTok"))
            .setMessage(labels.text("Shelter читает кнопки открытого окна TikTok на телефоне и выполняет только явно заданные команды. Содержимое окна остаётся на устройстве. Разрешение можно отозвать в настройках Android."))
            .setPositiveButton(labels.text("Настройки Android")) { _, _ ->
                openPermissionSettings(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
            }
            .setNegativeButton(labels.text("Отмена"), null).show()
    }

    private fun requestDevicePermission(permission: String, request: Int) {
        val asked = "requested:$permission"
        if (prefs.getBoolean(asked, false) && !shouldShowRequestPermissionRationale(permission)) {
            AlertDialog.Builder(this).setTitle(labels.text("Разрешения телефона"))
                .setMessage(labels.text("Разрешение можно включить на странице Shelter в настройках Android."))
                .setPositiveButton(labels.text("Настройки Android")) { _, _ ->
                    if (request == 9 || request == 13) openNotificationSettings()
                    else openPermissionSettings(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:$packageName")))
                }
                .setNegativeButton(labels.text("Отмена"), null).show()
        } else {
            prefs.edit().putBoolean(asked, true).apply()
            requestPermissions(arrayOf(permission), request)
        }
    }

    private fun allowMicrophone(action: String) {
        if (action == "continuous" && !TikTokVoiceService.ready()) { showTikTokPermission(); return }
        if (action in setOf("wake", "continuous", "screen") && !models.wake.isDirectory) {
            showSettings("voice")
            state("Скачайте пакет распознавания в настройках голоса.")
            return
        }
        if (action == "screen" && !Settings.canDrawOverlays(this)) {
            voicePermissionAction = action
            resumeScreenAfterOverlay = true
            openPermissionSettings(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName")))
            return
        }
        voicePermissionAction = action
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestDevicePermission(Manifest.permission.RECORD_AUDIO, 7)
            return
        }
        if (action == "permission") return
        if (action == "single") { listenOnce(); return }
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestDevicePermission(Manifest.permission.POST_NOTIFICATIONS, 9)
            return
        }
        if (!getSystemService(NotificationManager::class.java).areNotificationsEnabled()) {
            state("Для фонового режима включите уведомления Джарвиса в настройках Android.")
            openNotificationSettings()
            return
        }
        if (action !in setOf("continuous", "screen") && (mode == "pc" && !pcLinked() || mode == "cloud" && prefs.getString("cloud", "").isNullOrBlank())) {
            state("Сначала настройте выбранный режим помощника.")
            return
        }
        if (requestJob?.isActive == true || transferInProgress) {
            state("Дождитесь ответа или окончания загрузки.")
            return
        }
        sound.stop()
        tts?.stop()
        recognizer?.destroy()
        recognizer = null
        scope.launch {
            chat.closeLocal()
            if (!hasWindowFocus()) { state("Включите фоновый микрофон из открытого приложения."); return@launch }
            try {
                if (action == "screen") prefs.edit().putBoolean(CompanionOverlay.PREFERENCE, true).apply()
                startForegroundService(Intent(this@MainActivity, WakeService::class.java).apply {
                    if (action == "continuous") this.action = WakeService.CONTINUOUS
                    if (action == "screen") this.action = WakeService.SCREEN_COMPANION
                })
                if (action == "screen") {
                    val ready = withTimeoutOrNull(20_000) { WakeService.status.first { it in setOf(WakeService.WAITING, WakeService.WAITING_EN, WakeService.HANDS_FREE) } }
                    if (ready != null && hasWindowFocus()) moveTaskToBack(true)
                }
            } catch (_: IllegalStateException) { state("Включите фоновый микрофон из открытого приложения.") }
            catch (_: SecurityException) { state("Android не разрешил фоновый микрофон.") }
        }
    }

    private fun listenOnce() {
        sound.stop(); tts?.stop()
        val offline = Build.VERSION.SDK_INT >= 31 && SpeechRecognizer.isOnDeviceRecognitionAvailable(this)
        if (mode == "local" && !offline) { state("В системе нет офлайн-распознавания. Используйте текст или установите русский пакет распознавания; звук в облако не отправлен."); return }
        if (!offline && !prefs.getBoolean("systemSpeechAccepted", false)) {
            AlertDialog.Builder(this).setTitle(labels.text("Системное распознавание")).setMessage(labels.text("На этом телефоне распознаватель может использовать облако своего поставщика. Продолжить голосовой ввод?"))
                .setPositiveButton(labels.text("Продолжить")) { _, _ -> prefs.edit().putBoolean("systemSpeechAccepted", true).apply(); microphone() }
                .setNegativeButton(labels.text("Отмена"), null).show(); return
        }
        if (!offline && !SpeechRecognizer.isRecognitionAvailable(this)) {
            state("На телефоне нет распознавания речи. Можно написать текстом.")
            return
        }
        recognizer?.destroy()
        recognizer = if (offline) SpeechRecognizer.createOnDeviceSpeechRecognizer(this) else SpeechRecognizer.createSpeechRecognizer(this)
        recognizer!!.setRecognitionListener(this)
        recognizer!!.startListening(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, chat.voiceLocale)
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            putExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE, offline)
        })
        state("Слушаю…")
    }
    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grants: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grants)
        if (requestCode == cameraPairPermission) {
            if (permissions.firstOrNull() == Manifest.permission.CAMERA &&
                grants.firstOrNull() == PackageManager.PERMISSION_GRANTED) openPairScanner()
            else state("Камера не разрешена. Откройте QR с фото или введите код.")
            return
        }
        if (requestCode == 13) {
            if (grants.firstOrNull() == PackageManager.PERMISSION_GRANTED) scope.launch { personal.pollNotices() }
            return
        }
        if (requestCode == 10) {
            if (grants.firstOrNull() == PackageManager.PERMISSION_GRANTED) scope.launch {
                state(deviceActions.perform(DeviceCommand.Bluetooth(true)))
            } else state("Разрешение Bluetooth отклонено.")
            return
        }
        if (requestCode != 7 && requestCode != 9) return
        if (grants.firstOrNull() == PackageManager.PERMISSION_GRANTED) {
            if (voicePermissionAction == "permission_notification") {
                voicePermissionAction = ""
                if (screen == "settings") build()
            } else {
                resumeVoiceAfterPermission = true
                window.decorView.post { resumeAfterPermission() }
            }
        } else {
            voicePermissionAction = ""
            state(if (requestCode == 9) "Для фонового режима нужны уведомления." else "Микрофон недоступен. Можно написать текстом.")
        }
    }
    override fun onReadyForSpeech(params: Bundle?) { state("Говорите просьбу"); companion("Слушаю") }
    override fun onBeginningOfSpeech() { state("Слышу вас…") }
    override fun onRmsChanged(rmsdB: Float) {}
    override fun onBufferReceived(buffer: ByteArray?) {}
    override fun onEndOfSpeech() { state("Распознаю…"); companion("Готовлю ответ") }
    override fun onError(error: Int) {
        companion("Готова помочь", false)
        state(if (error in listOf(SpeechRecognizer.ERROR_NO_MATCH, SpeechRecognizer.ERROR_SPEECH_TIMEOUT)) "Не расслышал. Нажмите «Говорить» ещё раз." else "Распознавание недоступно (код $error). Можно написать текстом.")
    }
    override fun onResults(results: Bundle?) { if (!chatScreen()) return; results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()?.let { input.setText(it); send(it) } }
    override fun onPartialResults(results: Bundle?) { results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()?.let { if (chatScreen()) input.setText(it) } }
    override fun onEvent(eventType: Int, params: Bundle?) {}

    @Deprecated("Platform callback")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == cameraPairResult) {
            if (resultCode == RESULT_OK && pairingScreen()) {
                val result = com.journeyapps.barcodescanner.ScanIntentResult.parseActivityResult(resultCode, data)
                if (result.formatName == com.journeyapps.barcodescanner.ScanOptions.QR_CODE) confirmPairQr(result.contents)
                else confirmPairQr(null)
            }
            return
        }
        if (requestCode == photoPairResult) {
            if (resultCode == RESULT_OK && pairingScreen()) {
                val source = data?.data ?: return
                scope.launch {
                    try {
                        val payload = runInterruptible(Dispatchers.IO) { QrPairImages.decode(contentResolver, source) }
                        confirmPairQr(payload)
                    } catch (error: CancellationException) {
                        throw error
                    } catch (_: Exception) {
                        if (pairingScreen()) state("Не удалось прочитать QR с фото. Выберите более чёткое изображение.")
                    }
                }
            }
            return
        }
        if (requestCode in 16..17) {
            val id = selectedDownload
            selectedDownload = ""
            val uri = data?.data
            if (resultCode == RESULT_OK && uri != null && (requestCode == 16 || id.isNotBlank()))
                transferFile(uri, if (requestCode == 17) id else null)
            return
        }
        if (requestCode == 12 && resultCode == RESULT_OK) {
            val uri = data?.data ?: return
            state("Загружаю 3D…")
            scope.launch {
                try {
                    runInterruptible(Dispatchers.IO) { avatar.import(uri) }
                    state("Модель персонажа загружена.")
                    if (screen == "character") build()
                } catch (error: CancellationException) { throw error }
                catch (error: Exception) { fail(error) }
            }
            return
        }
        if (requestCode != 8 || resultCode != RESULT_OK) return
        val uri = data?.data ?: return
        if (transferInProgress || models.localIssue() != null) return
        downloadState = "Копирую модель на телефон…"
        downloadJob = scope.launch(start = CoroutineStart.LAZY) {
            try {
                stop(false)
                stopService(Intent(this@MainActivity, WakeService::class.java))
                chat.closeLocal()
                withContext(Dispatchers.IO) {
                val folder = File(filesDir, "models").apply { mkdirs() }
                val partial = File.createTempFile("assistant.import-", ".litertlm", folder)
                try {
                    val stream = requireNotNull(contentResolver.openInputStream(uri)) { "Не удалось открыть выбранный файл." }
                    stream.use { source -> partial.outputStream().use { output ->
                        val buffer = ByteArray(1024 * 1024); var total = 0L
                        while (true) { ensureActive(); val count = source.read(buffer); if (count < 0) break; total += count; require(total < 5L * 1024 * 1024 * 1024 && folder.usableSpace > 128L * 1024 * 1024) { "Недостаточно места или модель больше 5 ГБ" }; output.write(buffer, 0, count) }
                    } }
                    require(partial.length() > 1024) { "Файл модели пустой" }
                    brain.validate(partial.absolutePath, 8192)
                    ensureActive()
                    java.nio.file.Files.move(partial.toPath(), models.imported.toPath(),
                        java.nio.file.StandardCopyOption.REPLACE_EXISTING, java.nio.file.StandardCopyOption.ATOMIC_MOVE)
                } finally { partial.delete() }
                }
                prefs.edit().putBoolean("prefer_downloaded_model", false).apply()
                downloadState = "Модель импортирована и проверена."
            } catch (_: CancellationException) {
                downloadState = "Импорт отменён."
            } catch (error: Exception) {
                downloadState = error.message?.take(180) ?: "Импорт модели не удался."
            } finally {
                downloadJob = null
                if (!isFinishing && !isDestroyed && screen in setOf("settings", "tiktok")) build()
            }
        }
        downloadJob?.start()
        build()
    }
}
