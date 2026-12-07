"use client";

// Watch Party: watch one video together, in step.
//
// Start one from a video's details ("Watch Party"), then share the 6-letter
// code; others type it here. Play, pause and jumps by anyone are sent to the
// server (WebSocket) and everyone's player follows.
//
// Avoiding echo loops (see backend/app/watchparty.py): when this page applies
// someone else's change, the video fires its own play/pause/seeked events.
// Those must not be sent back, or the change would bounce around for ever.
// So: when this page applies a remote change it notes which events that will
// cause (a "seeked", a "play" or a "pause") and swallows exactly those; any
// other event is the viewer's own action and is sent. Messages caused by this
// page itself are ignored, older changes (lower state_version) are ignored,
// and the position is only corrected when it's more than 1.5 seconds off.

import type Hls from "hls.js";
import { Copy, LogIn, Play, SkipForward, Users } from "lucide-react";
import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { directStreamUrl, getParty, getTracks, type MediaItem, type MediaTracks, type PartyRoom, partySocketUrl, subtitleUrl } from "@/lib/api";
import { displayTitle, languageName, nextEpisode, preferredSubtitle } from "@/lib/library";
import { attachHls, browserCanPlayDirect, type CaptionCue, captionAt, loadSubtitleCues } from "@/lib/playback";
import { useFullscreenCaptions } from "@/lib/useFullscreenCaptions";
import { cn } from "@/lib/utils";

const DRIFT_SECONDS = 1.5;
const HEARTBEAT_MS = 10_000;
// An expected event that never comes (e.g. the browser skipped it) stops
// being expected after this long, so a later real action isn't swallowed.
const EXPECT_MS = 5_000;

type VideoEvent = "play" | "pause" | "seek";

type Props = {
  library: MediaItem[];
  // Set when a party was just started from a video's details.
  started: { code: string; memberId: number } | null;
};

type QueuedState = { state: PartyRoom; receivedAt: number };
type Unanswered = { mediaId: number; position: number; playing: boolean; at: number };

// The room state to restore after reloading the video, with this page's own
// control still unanswered on top: the room state we have is from before it
// (CodeRabbit). Only one for this episode counts: the party may have moved on.
function withUnanswered(latest: QueuedState, mine: Unanswered | null): QueuedState {
  if (!mine || mine.mediaId !== latest.state.media.id) return latest;
  return {
    state: { ...latest.state, current_position_seconds: mine.position, is_playing: mine.playing },
    receivedAt: mine.at,
  };
}

export function WatchPartyView({ library, started }: Props) {
  const [code, setCode] = useState(started?.code ?? "");
  const [joined, setJoined] = useState<{ code: string; memberId: number | null } | null>(
    started ? { code: started.code, memberId: started.memberId } : null,
  );
  const [error, setError] = useState<string | null>(null);

  async function join(event: FormEvent) {
    event.preventDefault();
    setError(null);
    try {
      const room = await getParty(code.trim());
      setJoined({ code: room.room_code, memberId: null });
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  return (
    <section aria-label="Watch Party" className="space-y-5">
      <h2 className="flex items-center gap-2 text-2xl font-bold tracking-tight text-white">
        <Users size={22} /> Watch Party
      </h2>
      {joined ? (
        <PartyRoomView key={joined.code} code={joined.code} memberId={joined.memberId} library={library} onLeave={() => setJoined(null)} />
      ) : (
        <form onSubmit={join} className="flex flex-wrap items-center gap-3 rounded-2xl bg-surface p-4 ring-1 ring-white/10">
          <p className="w-full text-sm text-white/60">
            To start one, open a video and press &quot;Watch Party&quot;. To join, type the code someone shared with you.
          </p>
          <label htmlFor="party-code" className="sr-only">
            Party code
          </label>
          <input
            id="party-code"
            data-testid="party-code"
            value={code}
            onChange={(e) => setCode(e.target.value.toUpperCase())}
            placeholder="Code, e.g. K7QM2D"
            maxLength={6}
            className="rounded-xl bg-white/5 px-4 py-2 font-mono tracking-widest text-white uppercase ring-1 ring-white/10"
          />
          <button type="submit" className="flex items-center gap-2 rounded-full bg-white px-4 py-2 text-sm font-semibold text-black">
            <LogIn size={16} /> Join
          </button>
          {error && (
            <p role="alert" className="w-full text-sm text-rose-300">
              {error}
            </p>
          )}
        </form>
      )}
    </section>
  );
}

function PartyRoomView({ code, memberId, library, onLeave }: { code: string; memberId: number | null; library: MediaItem[]; onLeave: () => void }) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const socket = useRef<WebSocket | null>(null);
  const me = useRef<number | null>(memberId);
  const clientId = useRef(`tab-${Math.random().toString(36).slice(2, 10)}`);
  const version = useRef(-1);
  // The newest room state received at all: an older one arriving late (each
  // message is sent on its own) must not bring back an earlier episode.
  const newestSeen = useRef(-1);
  // Events this page caused itself by applying a remote change (not to be sent).
  const expected = useRef<Record<VideoEvent, number>>({ play: 0, pause: 0, seek: 0 });
  // The first room state, applied once the video can play.
  const pending = useRef<{ state: PartyRoom; receivedAt: number } | null>(null);
  // The newest room state and when it arrived, to queue again when the video
  // is reloaded (switching to the converted copy starts it at 0:00).
  const latest = useRef<{ state: PartyRoom; receivedAt: number } | null>(null);
  // This page's last play/pause/seek while any of its controls is still
  // unanswered: which episode, where, and whether it was then playing.
  const unanswered = useRef<Unanswered | null>(null);
  const awaitingAnswers = useRef(0);
  const [room, setRoom] = useState<PartyRoom | null>(null);
  const [connection, setConnection] = useState<"connecting" | "connected" | "closed">("connecting");
  const [notice, setNotice] = useState<string | null>(null);
  const [needsClick, setNeedsClick] = useState(false);
  const mediaId = room?.media.id ?? null;
  const item = library.find((i) => i.id === mediaId) ?? null;
  const directOk = item ? browserCanPlayDirect(item.video_codec, item.audio_codec) : false;
  const [pickedMode, setPickedMode] = useState<{ id: number; mode: "direct" | "hls" } | null>(null);
  const mode: "direct" | "hls" = mediaId !== null && pickedMode?.id === mediaId ? pickedMode.mode : directOk ? "direct" : "hls";
  // Subtitle tracks come per video (the library list leaves them out).
  const [trackLists, setTrackLists] = useState<MediaTracks | null>(null);
  const roomTracks = trackLists?.media_id === mediaId ? trackLists.subtitle_tracks : null;
  const tracks = (roomTracks ?? []).filter((track) => track.supported);
  const [pickedSubtitle, setPickedSubtitle] = useState<{ id: number; track: string } | null>(null);
  const subtitle =
    mediaId !== null && pickedSubtitle?.id === mediaId ? pickedSubtitle.track : roomTracks ? preferredSubtitle(roomTracks) : "off";
  const [cues, setCues] = useState<CaptionCue[]>([]);
  const [caption, setCaption] = useState("");
  const cuesRef = useRef<CaptionCue[]>([]);
  const loadedMedia = useRef<number | null>(null);
  // While the room changes episode, the old video's pause/seek must not be sent.
  const holdEvents = useRef(false);
  const next = item ? nextEpisode(item, library) : null;

  // Make the local video match the room (only if it's noticeably off).
  const apply = useCallback((state: PartyRoom, receivedAt: number) => {
    const video = videoRef.current;
    if (!video || state.state_version < version.current) return;
    version.current = state.state_version;
    const elapsed = state.is_playing ? (performance.now() - receivedAt) / 1000 : 0;
    const target = state.current_position_seconds + elapsed;
    const until = performance.now() + EXPECT_MS;
    if (Math.abs(video.currentTime - target) > DRIFT_SECONDS) {
      expected.current.seek = until;
      video.currentTime = target;
    }
    if (state.is_playing && video.paused) {
      expected.current.play = until;
      video.play().then(
        () => setNeedsClick(false),
        () => {
          // The browser wants a click before playing with sound. No "play"
          // event is coming, so stop expecting one (the click must be sent).
          expected.current.play = 0;
          setNeedsClick(true);
        },
      );
    } else if (!state.is_playing && !video.paused) {
      expected.current.pause = until;
      video.pause();
    }
  }, []);

  // The connection to the room.
  useEffect(() => {
    let closedByUs = false;
    const ws = new WebSocket(partySocketUrl(code, memberId, clientId.current));
    socket.current = ws;
    awaitingAnswers.current = 0;
    unanswered.current = null;
    ws.onopen = () => setConnection("connected");
    ws.onclose = (event) => {
      // A connection this page closed itself (leaving, or React's development
      // mode connecting twice) says nothing about the current one: its late
      // "close" showed "closed" while the new connection was open (seen in the
      // browser tests).
      if (closedByUs) return;
      setConnection("closed");
      setNotice(event.reason || "The connection to the party closed.");
    };
    ws.onmessage = (event) => {
      const receivedAt = performance.now();
      let message;
      try {
        message = JSON.parse(event.data as string);
      } catch {
        // Not JSON (say, a proxy's error page): say so instead of getting stuck.
        setNotice("The party sent something unreadable. If playback stops following, leave and join again.");
        return;
      }
      if (message.room) {
        if (typeof message.room.state_version === "number" && message.room.state_version < newestSeen.current) {
          // Out of date: keep the notice (who joined or left), ignore the room.
          delete message.room;
          if (message.type !== "member_joined" && message.type !== "member_left") return;
        } else {
          newestSeen.current = Math.max(newestSeen.current, message.room.state_version ?? -1);
          latest.current = { state: message.room, receivedAt };
          setRoom(message.room);
        }
      }
      if (message.type === "member_joined") setNotice(`${message.member.display_name} joined`);
      else if (message.type === "member_left") setNotice(`${message.member.display_name} left`);
      // Any accepted message that moves the room to another episode (a join or
      // leave notice can be the first to carry it) is queued for that video's
      // canplay, replacing an older episode's queued state (CodeRabbit).
      const switching = message.room && message.room.media?.id !== loadedMedia.current;
      if (message.type === "snapshot" || switching) {
        if (message.type === "snapshot") me.current = message.you.id;
        if (switching && message.type !== "snapshot") holdEvents.current = true;
        pending.current = { state: message.room, receivedAt };
        if (message.room?.state_version != null) version.current = Math.max(version.current, message.room.state_version);
        return;
      }
      if (message.type === "state" || message.type === "sync") {
        // Our own change coming back is never re-applied.
        if (message.source_member_id === me.current && message.client_id === clientId.current) return;
        if (message.type === "state") {
          // Someone else's newer change: the server may drop the answers to
          // ours it overtook, so ours no longer stand in for the room.
          awaitingAnswers.current = 0;
          unanswered.current = null;
        }
        if (pending.current && latest.current && pending.current.state.media.id === latest.current.state.media.id) {
          // The video is reloading: this newer state replaces the queued one
          // and is applied at canplay, not lost to the new source (CodeRabbit).
          pending.current = withUnanswered(latest.current, unanswered.current);
          return;
        }
        apply(message.room, receivedAt);
      } else if (message.type === "ack" && message.room) {
        version.current = Math.max(version.current, message.room.state_version);
        // Only the last answer clears it: an earlier pause's answer must not
        // drop a later play still on its way (CodeRabbit).
        awaitingAnswers.current = Math.max(0, awaitingAnswers.current - 1);
        if (awaitingAnswers.current === 0) unanswered.current = null;
        // A reload waiting for the room's state gets the answered one, with
        // any of our later controls still unanswered on top (an earlier
        // play's answer must not undo a later pause; CodeRabbit).
        if (pending.current && latest.current && pending.current.state.media.id === latest.current.state.media.id) {
          pending.current = withUnanswered(latest.current, unanswered.current);
        }
      } else if (message.type === "error") {
        awaitingAnswers.current = Math.max(0, awaitingAnswers.current - 1);
        if (awaitingAnswers.current === 0) unanswered.current = null;
        // A refused control must not stay in a reload's queued state.
        if (pending.current && latest.current && pending.current.state.media.id === latest.current.state.media.id) {
          pending.current = withUnanswered(latest.current, unanswered.current);
        }
        setNotice(message.detail);
      }
    };
    const heartbeat = setInterval(() => {
      if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "heartbeat" }));
    }, HEARTBEAT_MS);
    return () => {
      closedByUs = true;
      clearInterval(heartbeat);
      ws.close();
    };
  }, [code, memberId, apply]);

  // Load the video (direct, or the converted HLS copy).
  useEffect(() => {
    const video = videoRef.current;
    if (!video || mediaId === null) return;
    loadedMedia.current = mediaId;
    let cancelled = false;
    let hls: Hls | null = null;
    if (mode === "direct") {
      video.src = directStreamUrl(mediaId);
    } else {
      void attachHls(video, mediaId, 0, "original", {
        onStatus: () => undefined,
        onBusy: () => undefined,
        onError: setNotice,
        isCancelled: () => cancelled,
      })
        .then((result) => {
          if (cancelled) result?.hls?.destroy();
          else hls = result?.hls ?? null;
        })
        .catch((err: unknown) => {
          // e.g. both conversion slots busy, FFmpeg failed, backend unreachable.
          if (!cancelled) setNotice(err instanceof Error ? err.message : String(err));
        });
    }
    return () => {
      cancelled = true;
      hls?.destroy();
      video.removeAttribute("src");
      video.load();
    };
  }, [mediaId, mode]);

  useEffect(() => {
    cuesRef.current = cues;
  }, [cues]);
  useFullscreenCaptions(videoRef, cues);

  useEffect(() => {
    if (mediaId === null) return;
    const controller = new AbortController();
    // Without the list there are just no subtitles to pick; playback is unaffected.
    getTracks(mediaId, controller.signal).then(setTrackLists, () => undefined);
    return () => controller.abort();
  }, [mediaId]);

  useEffect(() => {
    setCaption("");
    cuesRef.current = [];
    if (subtitle === "off" || mediaId === null) {
      setCues([]);
      return;
    }
    // Cleared first, so a failed load never leaves the previous language's
    // captions showing (also in the full-screen caption track).
    setCues([]);
    const controller = new AbortController();
    loadSubtitleCues(subtitleUrl(mediaId, subtitle), controller.signal)
      .then((nextCues) => {
        if (!controller.signal.aborted) setCues(nextCues);
      })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) setNotice(err instanceof Error ? err.message : String(err));
      });
    return () => controller.abort();
  }, [mediaId, subtitle]);

  const send = (type: VideoEvent) => {
    const video = videoRef.current;
    if (!video || holdEvents.current) return;
    if (expected.current[type] > performance.now()) {
      expected.current[type] = 0; // caused by applying a remote change: swallow it, once
      return;
    }
    if (socket.current?.readyState === WebSocket.OPEN) {
      // Bound to the episode it's for: refused if the party has moved on (CodeRabbit).
      socket.current.send(
        JSON.stringify({ type, position_seconds: video.currentTime, client_id: clientId.current, media_id: loadedMedia.current }),
      );
      if (loadedMedia.current !== null) {
        awaitingAnswers.current += 1;
        unanswered.current = {
          mediaId: loadedMedia.current,
          position: video.currentTime,
          // What the viewer sees after this control (a jump keeps it as it is).
          playing: type === "seek" ? !video.paused : type === "play",
          at: performance.now(),
        };
      }
    }
  };

  // Switching between the original file and the converted copy reloads the
  // video at 0:00: queue the room's state for the new copy and hold this
  // page's events until it's applied, so an early play can't rewind the
  // party (CodeRabbit).
  const switchMode = (id: number, next: "direct" | "hls") => {
    if (latest.current && latest.current.state.media.id === id) {
      pending.current = withUnanswered(latest.current, unanswered.current);
      holdEvents.current = true;
    }
    setPickedMode({ id, mode: next });
  };

  const onCanPlay = () => {
    if (!pending.current || pending.current.state.media.id !== loadedMedia.current) return;
    const { state, receivedAt } = pending.current;
    pending.current = null;
    holdEvents.current = false;
    apply(state, receivedAt);
  };

  const playNext = () => {
    if (!next || socket.current?.readyState !== WebSocket.OPEN) return;
    socket.current.send(JSON.stringify({ type: "media", media_id: next.id, client_id: clientId.current }));
  };

  return (
    <div className="space-y-4" data-testid="party-room">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-sm text-white/60">
            Code{" "}
            <button
              type="button"
              data-testid="party-room-code"
              onClick={() => void navigator.clipboard?.writeText(code)}
              className="inline-flex items-center gap-1 rounded-lg bg-white/10 px-2 py-0.5 font-mono tracking-widest text-white"
              title="Copy the code"
            >
              {code} <Copy size={12} />
            </button>{" "}
            · <span className={cn(connection === "connected" ? "text-emerald-300" : "text-amber-300")}>{connection}</span>
          </p>
          <h3 className="text-xl font-semibold text-white">{item ? displayTitle(item) : (room?.media.title ?? "Loading…")}</h3>
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => mediaId !== null && switchMode(mediaId, mode === "direct" ? "hls" : "direct")}
            className="rounded-full bg-white/10 px-3 py-1.5 text-sm text-white"
          >
            {mode === "direct" ? "Use converted copy" : "Use original file"}
          </button>
          <button type="button" onClick={onLeave} className="rounded-full bg-white/10 px-3 py-1.5 text-sm text-white">
            Leave
          </button>
        </div>
      </div>

      <div className="stage relative overflow-hidden rounded-3xl bg-black ring-1 ring-white/10">
        <video
          ref={videoRef}
          data-testid="party-player"
          controls
          playsInline
          className="aspect-video w-full bg-black"
          onCanPlay={onCanPlay}
          onError={(e) => {
            // The browser can't open the original file (say, an MKV with codecs it
            // knows): switch to the converted copy by itself, unless Direct was
            // picked by hand (CodeRabbit). Errors from emptying the player are ignored.
            const code = e.currentTarget.error?.code;
            const pickedByHand = pickedMode?.id === mediaId && pickedMode?.mode === "direct";
            if (mode === "direct" && mediaId !== null && !pickedByHand && (code === 3 || code === 4) && e.currentTarget.getAttribute("src") !== null) {
              switchMode(mediaId, "hls");
              setNotice("This browser couldn't play the original file, so the converted copy is used.");
            }
          }}
          onPlay={() => send("play")}
          onPause={() => send("pause")}
          onSeeked={() => send("seek")}
          onTimeUpdate={() => {
            const video = videoRef.current;
            if (!video) return;
            const line = captionAt(cuesRef.current, video.currentTime);
            setCaption((current) => (current === line ? current : line));
          }}
        />
        {caption && (
          <p
            data-testid="captions"
            className="pointer-events-none absolute inset-x-6 bottom-14 text-center text-lg leading-snug font-semibold whitespace-pre-line text-white"
            style={{ textShadow: "0 1px 2px #000, 0 0 8px #000" }}
          >
            {caption}
          </p>
        )}
        {needsClick && (
          <button
            type="button"
            onClick={() => {
              setNeedsClick(false);
              void videoRef.current?.play();
            }}
            className="absolute inset-0 flex items-center justify-center gap-2 bg-black/60 text-lg font-semibold text-white"
          >
            <Play size={24} /> Join playback
          </button>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-3 text-sm">
        <label className="flex items-center gap-2 text-white/60">
          Subtitles
          <select
            data-testid="party-subtitle-select"
            value={subtitle}
            onChange={(event) => mediaId !== null && setPickedSubtitle({ id: mediaId, track: event.target.value })}
            className="rounded-full bg-surface px-3 py-1.5 text-white ring-1 ring-white/10"
          >
            <option value="off">Off</option>
            {tracks.map((track) => (
              <option key={track.id} value={track.id}>
                {languageName(track.language)}
                {track.title && track.title !== track.language ? ` (${track.title})` : ""}
              </option>
            ))}
          </select>
        </label>
        {next && (
          <button
            type="button"
            data-testid="party-next-episode"
            onClick={playNext}
            className="ml-auto flex items-center gap-2 rounded-full bg-surface px-4 py-1.5 text-white ring-1 ring-white/10 hover:bg-surface-strong"
          >
            <SkipForward size={14} /> Next episode
          </button>
        )}
      </div>

      <p role="status" className="text-sm text-white/60 empty:sr-only" data-testid="party-notice">
        {notice}
      </p>
      <ul className="flex flex-wrap gap-2" aria-label="In this party" data-testid="party-members">
        {room?.members.map((m) => (
          <li key={m.id} className={cn("rounded-full px-3 py-1 text-sm", m.connected ? "bg-emerald-400/20 text-emerald-100" : "bg-white/10 text-white/60")}>
            {m.display_name}
            {m.id === me.current ? " (you)" : ""}
            {/* Not by colour alone (WCAG 1.4.1). */}
            {m.connected ? "" : " (away)"}
          </li>
        ))}
      </ul>
    </div>
  );
}
