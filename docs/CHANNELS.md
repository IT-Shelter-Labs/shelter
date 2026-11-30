# Discord voice and Telegram direct messages

## Discord voice

1. Add your bot from the [Discord Developer Portal](https://discord.com/developers/applications) to your server. Grant it View Channel, Connect, and Speak in the voice channel.
2. Open **Connections → Discord**, enter the bot token, server ID and your Discord user ID. Discord's Developer Mode enables **Copy ID** on the server and your user profile. You can enter a separate text channel for notifications.
3. Use **Check bot and channel** to validate the token, server and your current voice channel. The check can run before saving the form. Select **Install voice component** and wait for it to finish. Shelter reuses a compatible Node.js with npm or installs a verified copy in its own directory on Windows and Linux x64/ARM64. Other platforms can use Node.js 24.17 or newer with npm. [Node.js release and checksums](https://nodejs.org/en/blog/release/v24.22.3)
4. Choose a conversation model and voice in Shelter. Join a regular Discord voice channel yourself, then select **Join my channel**.
5. Speak in Discord. Shelter accepts audio from the configured account and plays the selected character's reply into the channel. Anyone in that channel can hear the reply.
6. Start speaking while the assistant is thinking or talking to interrupt the current reply. Say **«стоп»** to stop without asking a new question. **Interrupt reply** in Shelter stops the reply without using your microphone. Use **Disconnect bot** or leave the voice channel to end the session.

Switching characters in Shelter stops the current Discord reply and clears the call's conversation history. The next turn uses the new character and voice in the same channel.

If an utterance exceeds 18 seconds of audio, Shelter asks you to split it into shorter turns. It discards the partial recording and stays in the channel.

Incoming audio is buffered in memory. Shelter uses its existing speech recognition and voice synthesis, including the configured extensions if selected. The selected conversation model receives the recognized text and recent turns from this call. The connection page indicates whether that model is reached locally or over the network. The call ends when you leave or are moved to another channel.

When Discord resumes a briefly interrupted connection, Shelter can continue in the original channel. The panel shows **Reconnecting to voice…** while it waits, for up to 15 seconds. Interrupted audio is discarded. Only replies that complete playback enter the conversation history. If the bot is removed or moved, connect it again from your voice channel. [Discord voice connection lifecycle](https://github.com/discordjs/discord.js/blob/main/packages/voice/src/VoiceConnection.ts)

Shelter synthesizes each completed sentence and starts playing it while the rest of the answer is being generated. Voice interruption waits for sustained activity through the configured user's Discord audio stream. This avoids cutting a reply for a single audio spike. An interrupted reply is discarded from conversation history. Expand **Last reply preparation time** to see how long the first audio chunk took from the end of your utterance, along with separate recognition, model and synthesis timings. These timings are held in memory during the call.

**Check bot and channel** uses Discord's HTTP API. **Join my channel** then shows the stages for Gateway sign-in, channel permissions and connection to the voice server. The voice component uses an exact upstream discord.js/voice development release containing the DAVE transition recovery fix and davey 0.2. [Discord voice protocol](https://docs.discord.com/developers/topics/voice-connections) · [DAVE recovery change](https://github.com/discordjs/discord.js/pull/11676)

Shelter passes the configured HTTP proxy and system certificate settings to the voice process. Discord voice audio still needs the UDP connection described in the voice protocol. An HTTP check can pass even when the voice server is unreachable. [Node.js proxy support](https://nodejs.org/api/http.html#built-in-proxy-support) · [Discord voice transport](https://docs.discord.com/developers/topics/voice-connections)

If the channel is full, Shelter prompts you to free a slot or join another channel. Voice connection errors distinguish missing voice server details, the voice WebSocket, UDP and audio encryption negotiation. While connected, Shelter shows when the bot or your account is muted or deafened. The conversation resumes in the same channel after audio is enabled again.

## Telegram direct messages

1. Open **Connections → Telegram → Telegram direct messages** and install the optional Telegram component.
2. Open API development tools and create a Telegram application. Enter its API ID and API Hash. Choose **QR code** to scan from **Settings → Devices → Link Desktop Device** in Telegram on your phone, or choose **Sign-in code** and enter your phone number. The QR code refreshes while sign-in is open. If prompted, enter your Telegram two-step verification password. [Telegram account portal](https://my.telegram.org/apps) · [Telegram QR sign-in](https://core.telegram.org/api/qr-login)
3. Say **«Напиши в Телеграме Саше, что буду через десять минут»**, **«Поприветствуй Сашу в Телеграме»** or **«Поздравь Сашу с днём рождения в Телеграме»**. Shelter searches your Telegram contacts and drafts a message using the conversation model. For exact wording, type `Напиши в Телеграме Саше сообщение: Буду через десять минут` or `Напиши Саше «Буду через десять минут» в Телеграме`.
4. Confirm the recipient, edit the text if needed, then select **Send**. If several contacts match, the preview requires a selection. **Cancel** discards the draft.

After reviewing the recipient and text, you can also select **Confirm by voice** and say **«Отправь черновик»** into the desktop microphone. The draft locks the shown recipient and text for up to 15 seconds. Say **«стоп»** or turn off voice confirmation to edit them again. Ordinary wake-word commands resume when the voice review ends.

Shelter brings the draft review to the front when a voice request creates it, including when the app is in the tray. Send or discard that draft before starting a new one.

If Telegram doesn't confirm the send, check the chat. **Retry sending** keeps the reviewed recipient, text and Telegram request ID so the original message can be recognized on retry. A definitive refusal on the first attempt leaves the draft editable. [Telegram sendMessage](https://core.telegram.org/method/messages.sendMessage)

The model receives the drafting instruction. Contact records and login details stay outside its context. The Telegram session is stored locally with Windows account protection on Windows or owner-only file permissions on Linux. You can revoke it from Shelter or from Telegram's device settings. The Telegram bot continues to handle paired chat commands and notifications. [Telegram API configuration](https://core.telegram.org/api/obtaining_api_id) · [Telethon sessions](https://docs.telethon.dev/en/stable/concepts/sessions.html)

If the system uses an HTTP or HTTPS proxy, the personal account component can reach Telegram over MTProto carried by a secure WebSocket. Use **Update Telegram component** if Shelter detects an older installation that lacks proxy support. [Telegram transport documentation](https://core.telegram.org/mtproto/transports)

If Telegram revokes the session, sign in again and create a fresh draft. If Shelter cannot read the local session, use **Reset local session**, sign in again, and review the old session under **Devices** in Telegram.

## Architecture

OpenJarvis separates channel adapters, session storage, model routing, speech backends and capability policy. Its Discord companion demonstrates incoming text through the Gateway, and its boundary audit distinguishes channel transport from model traffic. Shelter applies these patterns through a managed Discord voice adapter, a bounded dialogue per connection, a text-only conversation route, visible model destination and explicit outbound Telegram review. The implementation reuses Shelter's recognition, synthesis, settings and model connections.

The OpenJarvis model training and energy benchmark modules target research workflows. Shelter's scenario scheduler, local memory and plugin manager cover their respective desktop tasks. OpenJarvis is distributed under Apache-2.0. [OpenJarvis](https://github.com/open-jarvis/OpenJarvis) · [Channel bridge implementation](https://github.com/open-jarvis/OpenJarvis/blob/main/src/openjarvis/server/channel_bridge.py)
