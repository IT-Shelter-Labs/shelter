import { createInterface } from "node:readline";
import { randomUUID } from "node:crypto";
import { PassThrough } from "node:stream";
import {
  ChannelType, Client, Events, GatewayIntentBits, PermissionsBitField,
} from "discord.js";
import {
  AudioPlayerStatus, createAudioPlayer, createAudioResource, EndBehaviorType, entersState,
  joinVoiceChannel, NetworkingStatusCode, StreamType, VoiceConnectionDisconnectReason, VoiceConnectionStatus,
} from "@discordjs/voice";
import OpusScript from "opusscript";

const SAMPLE_RATE = 48000;
const MAX_UTTERANCE = 18 * SAMPLE_RATE * 4;
const CAPTURE_DEADLINE_MS = 30_000;
const MAX_REPLY = 45 * SAMPLE_RATE * 4;
const MAX_CHUNK = SAMPLE_RATE * 4;
const INTERRUPT_FRAMES = Math.round(SAMPLE_RATE * 0.4);
const STOP_CANDIDATE_FRAMES = Math.round(SAMPLE_RATE * 0.12);
const STOP_CANDIDATE_LIMIT = 3 * SAMPLE_RATE * 4;
const INTERRUPT_RMS = 420;
// A streaming reply can temporarily run out of samples while a model finishes a sentence.
const player = createAudioPlayer({ behaviors: { maxMissedFrames: 4500 } });
const cli = createInterface({ input: process.stdin, terminal: false });
let client;
let connection;
let capture;
let awaiting = null;
let playback = null;
let readyForAudio = false;
let audioIssue = null;
let reconnectTimer;
let closed = false;

function emit(kind, data = {}) {
  process.stdout.write(JSON.stringify({ kind, ...data }) + "\n");
}

function stopReply() {
  const active = playback;
  awaiting = playback = null;
  player.stop(true);
  active?.stream.destroy();
}

function activeTurn() {
  return awaiting ?? playback?.turn ?? null;
}

function voicedFrames(pcm) {
  const frames = Math.floor(pcm.length / 4);
  if (!frames) return 0;
  let energy = 0;
  for (let offset = 0; offset + 4 <= pcm.length; offset += 4) {
    const sample = (pcm.readInt16LE(offset) + pcm.readInt16LE(offset + 2)) / 2;
    energy += sample * sample;
  }
  return energy >= frames * INTERRUPT_RMS ** 2 ? frames : 0;
}

function shutdown(error) {
  if (closed) return;
  closed = true;
  clearTimeout(reconnectTimer);
  if (error) emit("error", { error });
  capture?.destroy();
  stopReply();
  if (connection && connection.state.status !== VoiceConnectionStatus.Destroyed) connection.destroy();
  client?.destroy();
  cli.close();
  process.stdin.pause();
}

function captureTurn(receiver, id) {
  const overlapping = activeTurn();
  if (closed || !readyForAudio || audioIssue || capture || (!overlapping && player.state.status !== AudioPlayerStatus.Idle)) return;
  const stream = receiver.subscribe(id, { end: { behavior: EndBehaviorType.AfterSilence, duration: 780 } });
  capture = stream;
  let decoder = new OpusScript(SAMPLE_RATE, 2, OpusScript.Application.VOIP);
  let source;
  const chunks = [];
  let bytes = 0;
  let overlapFrames = 0;
  let peakOverlap = 0;
  let valid = true;
  let tooLong = false;
  const timeout = setTimeout(() => {
    tooLong ||= bytes > 0;
    finishCapture();
    stream.destroy();
  }, CAPTURE_DEADLINE_MS);
  stream.on("data", (packet) => {
    if (tooLong) return;
    try {
      if (source !== undefined && packet.ssrc !== source) {
        const previous = decoder;
        decoder = new OpusScript(SAMPLE_RATE, 2, OpusScript.Application.VOIP);
        previous.delete();
      }
      source = packet.ssrc;
      const raw = decoder.decode(packet.payload);
      if (overlapping && activeTurn() === overlapping) {
        const voiced = voicedFrames(raw);
        overlapFrames = voiced ? overlapFrames + voiced : Math.max(0, overlapFrames - raw.length / 4);
        peakOverlap = Math.max(peakOverlap, overlapFrames);
        if (overlapFrames >= INTERRUPT_FRAMES) {
          stopReply();
          emit("interrupted", { turn: overlapping });
        }
      }
      if (bytes + raw.length > MAX_UTTERANCE) {
        // Discard the partial question and drain the subscription until silence.
        tooLong = true;
        chunks.length = 0;
      } else {
        chunks.push(Buffer.from(raw));
        bytes += raw.length;
      }
    } catch (error) {
      valid = false;
      stream.destroy(error);
    }
  });
  stream.once("error", () => { if (!closed && readyForAudio) emit("audio-error"); });
  function finishCapture() {
    clearTimeout(timeout);
    if (closed || !readyForAudio || audioIssue || !valid || (!tooLong && bytes < SAMPLE_RATE)) return;
    if (!activeTurn()) {
      awaiting = randomUUID();
      if (tooLong) emit("utterance-too-long", { turn: awaiting });
      else emit("utterance", { turn: awaiting, pcm: Buffer.concat(chunks, bytes).toString("base64") });
    } else if (!tooLong && activeTurn() === overlapping && peakOverlap >= STOP_CANDIDATE_FRAMES && bytes <= STOP_CANDIDATE_LIMIT) {
      emit("stop-candidate", { turn: overlapping, pcm: Buffer.concat(chunks, bytes).toString("base64") });
    }
  }
  stream.once("end", finishCapture);
  stream.once("close", () => {
    clearTimeout(timeout);
    decoder.delete();
    if (capture === stream) capture = undefined;
  });
}

function voiceFailure() {
  const state = connection?.state;
  switch (state?.networking?.state?.code) {
    case NetworkingStatusCode.OpeningWs:
    case NetworkingStatusCode.Identifying:
      return "voice-socket";
    case NetworkingStatusCode.UdpHandshaking:
      return "voice-udp";
    case NetworkingStatusCode.SelectingProtocol:
      return "voice-protocol";
    default:
      return state?.status === VoiceConnectionStatus.Signalling ? "voice-signalling" : "voice";
  }
}

function blockedAudio(owner, bot) {
  if (bot?.serverMute || bot?.selfMute) return "bot-muted";
  if (owner?.serverDeaf) return "owner-server-deaf";
  if (owner?.selfDeaf) return "owner-deaf";
  if (bot?.serverDeaf || bot?.selfDeaf) return "bot-deaf";
  if (owner?.serverMute) return "owner-server-muted";
  if (owner?.selfMute) return "owner-muted";
  return null;
}

async function connect({ token, guildId, userId }) {
  if (client) return;
  client = new Client({ intents: [GatewayIntentBits.Guilds, GatewayIntentBits.GuildVoiceStates] });
  client.on(Events.Error, () => emit("network"));
  client.on(Events.ShardDisconnect, (event) => {
    if (event.code === 4004) shutdown("token");
  });
  let timer;
  const ready = new Promise((resolve, reject) => {
    timer = setTimeout(() => reject(new Error("gateway")), 18000);
    client.once(Events.ClientReady, resolve);
  });
  try {
    await Promise.all([ready, client.login(token)]);
  } catch (error) {
    shutdown(error.code === "TokenInvalid" || error.status === 401 ? "token" : "gateway");
    return;
  } finally {
    clearTimeout(timer);
  }
  if (closed) return;
  if (client.user.id === userId) { shutdown("owner-id"); return; }
  emit("connect-step", { step: "check-channel" });
  const guild = client.guilds.cache.get(guildId);
  if (!guild?.available) { shutdown("guild"); return; }
  const state = guild.voiceStates.cache.get(userId);
  const channel = state?.channel;
  if (channel?.type !== ChannelType.GuildVoice) { shutdown("owner-voice"); return; }
  const member = guild.members.me ?? await guild.members.fetchMe();
  if (closed) return;
  const permissions = channel.permissionsFor(member);
  if (!permissions?.has([PermissionsBitField.Flags.ViewChannel, PermissionsBitField.Flags.Connect, PermissionsBitField.Flags.Speak])) {
    shutdown("permissions");
    return;
  }
  if (channel.full && guild.voiceStates.cache.get(client.user.id)?.channelId !== channel.id &&
      !permissions.has(PermissionsBitField.Flags.MoveMembers)) {
    shutdown("channel-full");
    return;
  }
  emit("connect-step", { step: "voice-server" });
  connection = joinVoiceChannel({
    guildId, channelId: channel.id, adapterCreator: guild.voiceAdapterCreator, selfDeaf: false,
  });
  connection.on("error", () => shutdown(voiceFailure()));
  try {
    await entersState(connection, VoiceConnectionStatus.Ready, 15000);
  } catch {
    shutdown(voiceFailure());
    return;
  }
  if (closed) return;
  const ownerInChannel = () => guild.voiceStates.cache.get(userId)?.channelId === channel.id;
  const updateAudio = (force = false) => {
    const issue = blockedAudio(guild.voiceStates.cache.get(userId), guild.voiceStates.cache.get(client.user.id));
    if (!force && issue === audioIssue) return;
    audioIssue = issue;
    if (issue) capture?.destroy();
    const stopOutput = ["bot-muted", "owner-deaf", "owner-server-deaf"].includes(issue);
    if (stopOutput) stopReply();
    emit("audio-status", { issue, stopOutput });
  };
  const announceReady = () => {
    if (!ownerInChannel()) { shutdown("owner-left"); return; }
    if (connection.joinConfig.channelId !== channel.id) { shutdown("voice"); return; }
    clearTimeout(reconnectTimer);
    reconnectTimer = undefined;
    readyForAudio = true;
    emit("ready", { channel: channel.name, bot: client.user.username });
    updateAudio(true);
  };
  if (!ownerInChannel()) { shutdown("owner-left"); return; }
  connection.subscribe(player);
  connection.receiver.speaking.on("start", (id) => {
    if (id === userId && ownerInChannel()) captureTurn(connection.receiver, id);
  });
  client.on(Events.VoiceStateUpdate, (oldState, newState) => {
    if (newState.guild.id !== guildId) return;
    if (newState.id === userId && oldState.channelId === channel.id && newState.channelId !== channel.id) shutdown("owner-left");
    if (newState.id === client.user.id && newState.channelId !== channel.id) shutdown("voice");
    if (!closed && readyForAudio && (newState.id === userId || newState.id === client.user.id)) updateAudio();
  });
  connection.on("stateChange", (previous, state) => {
    if (closed || state.status === previous.status) return;
    if (state.status === VoiceConnectionStatus.Destroyed || (state.status === VoiceConnectionStatus.Disconnected &&
        [VoiceConnectionDisconnectReason.WebSocketClose, VoiceConnectionDisconnectReason.Manual].includes(state.reason))) {
      shutdown("voice");
    } else if (state.status === VoiceConnectionStatus.Ready) {
      announceReady();
    } else if (!reconnectTimer) {
      if (!ownerInChannel()) { shutdown("owner-left"); return; }
      readyForAudio = false;
      capture?.destroy();
      stopReply();
      emit("reconnecting");
      // discord.js handles resuming and signalling. Never initiate a new join here.
      reconnectTimer = setTimeout(() => shutdown("reconnect"), 15000);
    }
  });
  announceReady();
}

player.on("error", () => {
  const turn = playback?.turn;
  playback?.stream.destroy();
  playback = null;
  if (!closed && readyForAudio) emit("audio-error", { turn });
});
player.on(AudioPlayerStatus.Idle, () => {
  const active = playback;
  playback = null;
  active?.stream.destroy();
  if (!closed && readyForAudio && active) emit(active.finished ? "idle" : "audio-error", { turn: active.turn });
});

function playChunk(turn, pcm) {
  if (!readyForAudio || !turn || (awaiting !== turn && playback?.turn !== turn) || playback?.finished) return;
  const audio = Buffer.from(pcm, "base64");
  if (!audio.length || audio.length % 4 || audio.length > MAX_CHUNK || (playback?.bytes ?? 0) + audio.length > MAX_REPLY) {
    stopReply();
    emit("audio-error", { turn });
    return;
  }
  if (!playback) {
    const stream = new PassThrough();
    playback = { turn, stream, bytes: 0, finished: false };
    awaiting = null;
    player.play(createAudioResource(stream, { inputType: StreamType.Raw }));
    emit("playing", { turn });
  }
  playback.bytes += audio.length;
  playback.stream.write(audio);
}

cli.on("line", (line) => {
  if (closed) return;
  if (line.length > 300_000) { shutdown("bridge"); return; }
  try {
    const message = JSON.parse(line);
    if (message.op === "join") void connect(message).catch(() => shutdown("voice"));
    if (message.op === "stop") shutdown();
    if (message.op === "release" && awaiting === message.turn) awaiting = null;
    if (message.op === "interrupt" && message.turn && (awaiting === message.turn || playback?.turn === message.turn)) {
      stopReply();
    }
    if (message.op === "play-chunk") playChunk(message.turn, message.pcm);
    if (message.op === "play-end" && playback && playback.turn === message.turn && !playback.finished) {
      playback.finished = true;
      playback.stream.end();
    }
  } catch { shutdown("bridge"); }
});
cli.on("close", () => shutdown());
emit("hello");
