# Connections

[Documentation](../README.md) · [Settings](settings.md)

Open **Connections**, then select **Configure** on a card. Start the core from **Home** before testing a connection. Use **Check** to test the values on the form and **Save** to keep them. Keep tokens and passwords out of screenshots and reports.

| Connection | Setup and first action |
| --- | --- |
| Discord | For voice, enter the bot token, server ID and your user ID. Install the voice component and select **Join my channel** while you're in a voice channel. You can also configure shortcuts for mute and deafen or a text channel for bot notifications. [Voice setup and diagnostics](../CHANNELS.md#discord-voice) |
| Telegram bot | Enter your bot token and pair a private chat with the code shown in Shelter. Use `/help` for the menu, `/scenarios` to list enabled scenarios and `/stop` to end an active request. Use `/voice on` for audio replies and `/notify on` for timers and reminders. |
| Telegram direct messages | Install the account component and sign in by QR or code using your Telegram API ID and hash. Ask Shelter to draft a message, review the recipient and wording, then send it. [Account setup and approval](../CHANNELS.md#telegram-direct-messages) |
| OBS Studio | Enable the OBS WebSocket server, then enter its address and password in Shelter. Use the connection check before controlling recording, replay, scenes, sources or the microphone. |
| Smart home | Connect Home Assistant with its URL and token, or enter your Yandex Smart Home token. Check the connection, then try controlling a discovered device by name or use it in a scenario. |
| Steam | Keep Steam installed locally. Shelter detects supported Steam libraries. Try asking it to launch a game by its library name. |
| Phone | Enable the phone remote on the PC and pair from Android or the browser using the address and pairing details shown in Shelter. Use it for text and voice requests, status and stop. [Phone pairing (Русский)](../COMPANION.md) · [Android modes](../GUIDE.md#android) |
| Extensions | Install from the catalog or select a trusted `.jarvis-plugin.zip`. Review its permissions before enabling it. Extensions can add actions, speech, events, widgets and character reactions. [Extension guide (Русский)](../PLUGINS.md) |
| External tools (MCP) | Enable MCP and configure the service in the card. Check the reported tools, then enable the ones you want. Call a configured tool from a scenario. |

For Telegram, the bot is the chat where you talk to Shelter. The personal account connection is used when you ask Shelter to write to one of your contacts. You can disconnect these connections separately.
