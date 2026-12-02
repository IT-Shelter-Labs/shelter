# Settings

[Documentation](../README.md) · [Installation troubleshooting](../GUIDE.md#if-setup-stops)

## Voice and hearing

- Select and test your **Microphone**. Choose GigaAM, Vosk or an installed compatible recognition extension. Use **Components** to install missing recognition models.
- Configure how the character addresses you and how it listens for its name. For owner recognition, follow the recording prompts in **Owner recognition**. To test a single request, use **Speak** from Home.
- Under **Voice**, select and preview the active character's voice, then adjust playback. The trained Jarvis profile downloads on supported NVIDIA systems. Ruslan is the lightweight CPU voice used for fallback when configured. Available voices depend on the character and installed components. [Character assets and voices](../../THIRD_PARTY.md)
- To synthesize new lines from a character's recording, add the sample in **Character**, install **Signature voice**, and choose **Character voice · Qwen**. **Preview Qwen voice** waits for the selected voice to be ready and reports a setup problem if it fails. **Recorded clips + fallback voice** plays recordings for assigned commands and uses a lightweight voice for new lines.

## Models and reasoning

1. Select models for **Conversation**, **Complex tasks** and **Vision**. Use an image-capable model for questions about screenshots.
2. Choose a built-in local model or add a provider. Set its endpoint, model and credentials, then test the connection. Local models require Ollama or a compatible configured server. [Provider setup (Русский)](../CLOUD_MODELS.md)
3. Assign an image-generation provider if you want to generate images. Review the context-sharing options of cloud providers so you know what can accompany a request.
4. Enable model-assisted action chains if you want Shelter to interpret phrasing it cannot map to an existing desktop action. Review the actions before approving a chain.

## Appearance

- Set the interface language and visual preferences under **This window**. The language switch changes UI labels. Desktop speech recognition uses the language of the selected recognizer.
- In **Jarvis window on screen**, choose the full window, compact reactor or no window. Use **Character** for avatar models and **Appearance** for how and when they appear.
- On Windows, press **Ctrl+Alt+Shift+H** or use the Shelter tray menu to hide the 3D character. If a tool that styles desktop windows makes the overlay blurry, exclude Shelter from its window effects or switch to **No window**.
- Use **Gaming mode** to control notifications and the overlay while playing. [Platform differences (Русский)](../PLATFORMS.md)

## System and diagnostics

- **Startup** controls when Shelter and its core start. Use **Restart core** after a recoverable runtime failure.
- **Components** installs and repairs speech, voice and local model dependencies. If Vosk repeatedly fails to download, use the ZIP download and import buttons in the installer or Components.
- **Maintenance** gives access to logs and data folders. **Copy report** records the application's current status. Review it before sharing and include the short relevant error from the core log when asking for help.

### Updates and profile

1. In **Settings → System and diagnostics → Shelter updates**, select **Check for updates**. When a compatible release appears, choose **Download update**, then **Install and restart**. Shelter compares versions and verifies the download against the size and SHA-256 reported by its GitHub repository.
2. Enable **Automatic updates** in setup or settings to download in the background. A verified update installs when you select **Quit** from the tray menu. To install immediately, use **Install and restart**.
3. An in-place update or reinstall keeps your profile, local configuration and installed components. If migrating from an older Windows release, run the new installer in the same folder and select the option to keep the existing installation. On Linux, run the new archive's installer with the existing directory.
4. Use **Reset profile** to start setup again. Shelter moves `data/` and any `config.yaml` into a `profile-backup-*` folder beside them. It continues to use installed models and components. To restore the old profile, quit Shelter, move the current `data/` and `config.yaml` to a separate location, then move the previous copies back under the same Windows account or Linux user. [Releases](https://github.com/IT-Shelter-Labs/shelter/releases)
