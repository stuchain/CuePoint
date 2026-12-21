import path from "node:path";

import type { MpvEndFile, MpvStartFile } from "./mpvClient";
import { isLocalFilePath } from "./localFilePath";

type PlayerEvent =
  | { kind: "start"; info: MpvStartFile }
  | { kind: "end"; info: MpvEndFile }
  | { kind: "idle" };
import {
  FailureReporter,
  failureWords,
  type FailureReport,
  type PlayerNotice,
} from "./playbackFailures";
import {
  PlaybackQueue,
  type QueueItem,
  type QueueItemInput,
  type QueueSnapshot,
  type QueueWindow,
  type RepeatMode,
} from "./playbackQueue";
import {
  SYSTEM_DEFAULT_DEVICE,
  isAudioOutputFailure,
  type AudioSettings,
  type PlayerSnapshot,
  type PlayerSupervisor,
} from "./playerSupervisor";

/**
 * Where the queue meets mpv (PLAYER-04, DEC-050).
 *
 * `PlaybackQueue` decides what plays next and knows nothing about processes;
 * `PlayerSupervisor` runs mpv and knows nothing about queues. This joins them,
 * and owns the one genuinely subtle thing in between: **gapless playback**.
 *
 * ## How gapless works, and why it shapes this file
 *
 * `--gapless-audio=yes` only removes the gap *inside mpv's own playlist*. If
 * CuePoint waited for `end-file` and then loaded the next track, there would be
 * a gap between every pair of tracks — the exact thing DEC-056 promises there
 * will not be. So the next track is appended to mpv's playlist *while the
 * current one is still playing*, and mpv walks into it by itself.
 *
 * That means mpv, not CuePoint, decides the moment of the transition, and this
 * class has to notice it after the fact. It does that with playlist entry ids:
 * `loadfile` returns the id of the entry it created, and the `start-file` event
 * carries the id of the entry mpv just began. Positions cannot be used —
 * mpv reports `playlist-pos` as -1 until playback actually starts, and indices
 * shift as the playlist changes. Ids are stable, which is the same reason the
 * queue tracks its current item by identity.
 *
 * Manual actions — next, previous, jumping — use `replace` instead, which
 * clears mpv's playlist and starts immediately. A gap there is not a defect: the
 * user asked for the change and expects it to happen now.
 */

interface PlaybackControllerOptions {
  queue?: PlaybackQueue;
  /** Injected in tests. */
  random?: () => number;
  /** How long failures are coalesced before being reported (PLAYER-10). */
  failureWindowMs?: number;
}

interface PlaybackControllerSnapshot extends PlayerSnapshot {
  queue: QueueSnapshot;
}

type ControllerListener = (snapshot: PlaybackControllerSnapshot) => void;
type NoticeListener = (notice: PlayerNotice) => void;

/** What `releaseFiles` hands back so `reacquire` can carry on. */
export interface PlaybackRelease {
  filePath: string;
  positionSeconds: number | null;
  paused: boolean;
}

/** A path as it is compared: normalised, and without case on the systems that ignore it. */
export function samePath(file: string): string {
  const normal = path.normalize(file);
  return process.platform === "win32" || process.platform === "darwin" ? normal.toLowerCase() : normal;
}

export class PlaybackController {
  private readonly queue: PlaybackQueue;
  private readonly listeners = new Set<ControllerListener>();
  private readonly unsubscribes: Array<() => void> = [];

  /** mpv playlist entry id -> queue item id. */
  private entryToItem = new Map<number, string>();
  /** The queue item currently preloaded into mpv, if any. */
  private preloadedItemId: string | null = null;
  /** mpv's playlist entry for the preload, so a stale one can be taken out. */
  private preloadedEntryId: number | null = null;

  /** Coalesces failures into one message per run (PLAYER-10, DEC-054). */
  private readonly failures: FailureReporter;
  /**
   * Tracks that failed one after another with none playing in between. The reporter's own
   * count is flushed after a quiet window, which a slow failure (a dead network share) always
   * outlasts, so only this count can tell that the whole queue has been tried (DEC-054).
   */
  private failuresInARow = 0;
  /** The file `releaseFiles` let go of, until `reacquire`. Play must not load it meanwhile. */
  private releasedPath: string | null = null;
  private readonly noticeListeners = new Set<NoticeListener>();
  private noticeSequence = 0;

  /**
   * The item that just failed and has not been answered yet.
   *
   * mpv normally walks past a broken file into the entry preloaded behind it,
   * and then this is cleared by `start-file`. When it does not — nothing was
   * preloaded, or the append lost the race with the failure — mpv goes idle
   * instead, and this is what tells `onPlayerIdle` that the silence is a
   * stalled queue rather than a player that was idle anyway.
   */
  private failedAwaitingAdvance: string | null = null;

  /**
   * Bumped by every deliberate load.
   *
   * `loadfile … replace` clears mpv's playlist, so an append that was already
   * in flight when it happened describes a playlist that no longer exists.
   * Recording its entry id would leave a mapping that makes mpv look like it
   * advanced to a track nobody queued.
   */
  private generation = 0;
  /** Loads with `replace` still waiting on mpv; while any is, older entries are not followed. */
  private replacing = 0;

  /**
   * mpv's events about entries an append in flight has not named yet.
   *
   * mpv fails a missing file in about a millisecond, so it can start the entry
   * an append just added, fail it and go idle before the append's reply says
   * which entry id it was. Taken as they arrive, the start is unknown and
   * dropped, the queue stays a track behind, and the idle looks like mpv
   * having moved on: the queue stalls with tracks untried. Held instead, and
   * replayed in order once the id is known. Null when no append is in flight.
   */
  private unnamed: PlayerEvent[] | null = null;
  private appendsInFlight = 0;

  constructor(
    private readonly player: PlayerSupervisor,
    options: PlaybackControllerOptions = {},
  ) {
    this.queue = options.queue ?? new PlaybackQueue({ random: options.random });
    this.failures = new FailureReporter({
      windowMs: options.failureWindowMs,
      onReport: (report) => this.onFailureReport(report),
      isSettling: () => this.failedAwaitingAdvance !== null,
    });

    this.unsubscribes.push(
      this.player.onSnapshot(() => this.publish()),
      this.player.onStartFile((info) => this.onStartFile(info)),
      this.player.onEndFile((info) => this.onEndFile(info)),
      this.player.onIdle(() => this.onPlayerIdle()),
    );
  }

  // -------------------------------------------------------------------------
  // Reading
  // -------------------------------------------------------------------------

  snapshot(): PlaybackControllerSnapshot {
    return { ...this.player.getSnapshot(), queue: this.queue.snapshot() };
  }

  /**
   * One page of the queue, for the panel (PLAYER-08).
   *
   * Served from the queue already in memory rather than re-queried from the
   * engine: main built these items when the view was resolved (PLAYER-05) and
   * they are the queue, so asking the engine again could only disagree.
   */
  queueWindow(offset: number, limit: number): QueueWindow {
    return this.queue.window(offset, limit);
  }

  onSnapshot(listener: ControllerListener): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  private publish(): void {
    if (this.listeners.size === 0) return;
    const snapshot = this.snapshot();
    for (const listener of this.listeners) listener(snapshot);
  }

  /**
   * Subscribe to things the user should be told once (PLAYER-10).
   *
   * Separate from the snapshot stream on purpose: a snapshot is state, and a
   * subscriber that arrives late is entitled to all of it. A notice is an
   * event — replaying it would put a toast about a track that failed ten
   * minutes ago in front of someone who just opened a window.
   */
  onNotice(listener: NoticeListener): () => void {
    this.noticeListeners.add(listener);
    return () => this.noticeListeners.delete(listener);
  }

  private emitNotice(notice: Omit<PlayerNotice, "id">): void {
    this.noticeSequence += 1;
    const full: PlayerNotice = { ...notice, id: this.noticeSequence };
    for (const listener of this.noticeListeners) listener(full);
  }

  private onFailureReport(report: FailureReport): void {
    this.emitNotice({
      kind: "track-failed",
      message: report.message,
      count: report.count,
      stopped: report.stopped,
    });
  }

  dispose(): void {
    for (const unsubscribe of this.unsubscribes.splice(0)) unsubscribe();
    this.listeners.clear();
    this.noticeListeners.clear();
    this.failures.dispose();
  }

  // -------------------------------------------------------------------------
  // Starting playback
  // -------------------------------------------------------------------------

  /**
   * Play a view's worth of tracks, starting at one of them (DEC-012).
   *
   * Replaces whatever was queued, which is what double-clicking means.
   */
  async playQueue(items: readonly QueueItemInput[], startIndex = 0): Promise<void> {
    this.failuresInARow = 0;
    const start = this.queue.replace(items, startIndex);
    if (!start) {
      await this.stop();
      return;
    }
    await this.playCurrent();
  }

  /** DEC-013's Play Next: insert after the current track, do not interrupt. */
  async playNextItems(items: readonly QueueItemInput[]): Promise<void> {
    this.queue.playNext(items);
    // What comes next just changed, so whatever mpv has preloaded is wrong.
    await this.refreshPreload();
    this.publish();
  }

  /** DEC-013's Add to Queue: append, do not interrupt. */
  async addToQueue(items: readonly QueueItemInput[]): Promise<void> {
    const wasEmpty = this.queue.isEmpty;
    this.queue.append(items);
    if (wasEmpty && this.queue.current === null) {
      // Adding to an empty queue does not start playback; PLAYER-06 decides
      // whether a button does. But the first item is now "next", so mpv should
      // know about it if something is already running.
      this.publish();
      return;
    }
    await this.refreshPreload();
    this.publish();
  }

  private async playCurrent(resume?: { seconds: number; paused: boolean }): Promise<void> {
    // An item with no path cannot be handed to mpv at all, so it fails here
    // rather than there (PLAYER-10). A loop rather than recursion: a queue of
    // fifty thousand such items would otherwise be fifty thousand stack frames.
    let current = this.queue.current;
    while (current && !isLocalFilePath(current.filePath)) {
      const reason = current.filePath.trim() === "" ? "no file path" : "not a file";
      this.queue.markFailed(current.id, failureWords(reason));
      this.failures.record({ title: current.title, reason });
      this.failuresInARow += 1;
      const upcoming = this.stillWorthTrying() ? this.queue.next() : null;
      if (!upcoming) {
        await this.stop();
        this.failures.stopped();
        return;
      }
      current = this.queue.current;
    }
    if (!current) {
      await this.stop();
      return;
    }

    const generation = ++this.generation;
    this.failedAwaitingAdvance = null;
    // Until mpv answers, a start it reports is of an entry this load replaces.
    this.replacing += 1;
    let entryId: number | null;
    try {
      entryId = await this.player.play(current.filePath, resume);
    } finally {
      this.replacing -= 1;
    }
    // A newer load happened while this one was in flight; that one owns mpv.
    if (generation !== this.generation) return;
    // `replace` cleared mpv's playlist, so every previous mapping is stale.
    this.entryToItem.clear();
    this.preloadedItemId = null;
    this.preloadedEntryId = null;
    if (entryId !== null) this.entryToItem.set(entryId, current.id);
    await this.refreshPreload(generation);
    this.publish();
  }

  /**
   * Whether it is still worth handing mpv another track.
   *
   * A disconnected drive fails every track in the queue, and mpv fails a file
   * it cannot open far faster than it plays one — so without this a 5,000-track
   * queue would be walked in a couple of seconds, and a repeating one would be
   * walked forever. Once the current run of failures covers the whole queue,
   * everything has been tried and playback stops (DEC-054).
   */
  private stillWorthTrying(): boolean {
    if (this.queue.length === 0) return false;
    return this.failuresInARow < this.queue.length;
  }

  /**
   * Make sure mpv has the right next track appended, and only that one.
   *
   * Called whenever "what comes next" changes: a new track started, the queue
   * was edited, shuffle or repeat changed. When the answer is already loaded
   * this does nothing, so ordinary playback appends each track exactly once.
   */
  private refreshPreload(generation = this.generation): Promise<void> {
    // Queue edits arrive from separate IPC calls that do not wait for each other. Two refreshes
    // interleaving around the awaits below would each see a different "preloaded" entry and
    // leave mpv with a track the queue no longer has next. So they run one at a time, and each
    // one reads the queue when it starts, which makes the last edit win.
    const run = this.refreshChain.then(() => this.refreshPreloadNow(generation));
    this.refreshChain = run.then(
      () => undefined,
      () => undefined,
    );
    return run;
  }

  private async refreshPreloadNow(generation: number): Promise<void> {
    if (!this.player.isRunning) return;
    // Everything in the queue has failed. Feeding mpv another entry is what
    // "spinning through the queue at speed" looks like; letting it run dry is
    // what makes it stop, and `onPlayerIdle` says so once.
    if (!this.stillWorthTrying()) {
      this.preloadedItemId = null;
      return;
    }
    // Nothing is playing, so nothing "comes next". Without this, a queue that
    // has finished would still report its first track as upcoming — and
    // editing the queue afterwards would quietly hand mpv a track to play.
    if (this.queue.currentId === null) {
      this.preloadedItemId = null;
      return;
    }
    const upcoming = this.queue.peekNext();

    if (!upcoming) {
      // Nothing should follow. A stale entry is taken back out of mpv's playlist;
      // if that is not possible it is simply not followed — `onStartFile`
      // re-checks the queue when mpv reaches it.
      await this.dropStalePreload();
      this.preloadedItemId = null;
      return;
    }
    if (this.preloadedItemId === upcoming.id) return;

    await this.dropStalePreload();
    if (generation !== this.generation) return;
    // The queue changed while the stale entry was being taken back out.
    if (this.queue.peekNext()?.id !== upcoming.id) return this.refreshPreloadNow(generation);

    this.appendsInFlight += 1;
    this.unnamed ??= [];
    let entryId: number | null;
    try {
      // A location that is not a local file is handed over empty: mpv fails it at once and the
      // item is reported failed, where the address itself would be fetched (K4).
      entryId = await this.player.enqueue(
        isLocalFilePath(upcoming.filePath) ? upcoming.filePath : "",
      );
    } catch (error) {
      this.appendsInFlight -= 1;
      this.replayUnnamed();
      throw error;
    }
    this.appendsInFlight -= 1;
    // A `replace` happened while this append was in flight: mpv's playlist is
    // not the one this entry id belongs to any more.
    if (generation !== this.generation) {
      this.replayUnnamed();
      return;
    }
    if (entryId !== null) this.entryToItem.set(entryId, upcoming.id);
    this.preloadedItemId = upcoming.id;
    this.preloadedEntryId = entryId;
    this.replayUnnamed();
    // The queue changed while the append was in flight: take the entry back out and redo.
    if (this.queue.peekNext()?.id !== upcoming.id) {
      await this.dropStalePreload();
      if (generation === this.generation) return this.refreshPreloadNow(generation);
    }
  }

  /**
   * Remove the preloaded entry that no longer matches "what is next" from mpv's
   * playlist, so mpv cannot walk into it. If mpv has already started it, it stays
   * and `onStartFile` follows the queue instead.
   */
  /** Tail of the serialized preload refreshes. Never rejects. */
  private refreshChain: Promise<void> = Promise.resolve();

  private async dropStalePreload(): Promise<void> {
    const entryId = this.preloadedEntryId;
    this.preloadedEntryId = null;
    if (entryId === null) return;
    // The mapping is forgotten only once mpv has really taken the entry out: until then a start
    // event for it is still recognised, and `onStartFile` follows the queue instead.
    const removed = await this.player.removePreloaded(entryId);
    if (removed) this.entryToItem.delete(entryId);
    this.preloadedItemId = null;
  }

  /** True when an event names an entry that an append in flight may yet name. */
  private holdsFor(entryId: number | null | undefined): boolean {
    if (this.unnamed === null) return false;
    // Once one event is held, everything after it waits too, so that order is kept.
    if (this.unnamed.length > 0) return true;
    return entryId != null && !this.entryToItem.has(entryId);
  }

  /** Handles the held events now that the appends in flight have answered. */
  private replayUnnamed(): void {
    if (this.appendsInFlight > 0 || this.unnamed === null) return;
    const held = this.unnamed;
    this.unnamed = null;
    for (const event of held) {
      if (event.kind === "start") this.onStartFile(event.info);
      else if (event.kind === "end") this.onEndFile(event.info);
      else this.onPlayerIdle();
    }
  }

  // -------------------------------------------------------------------------
  // mpv moved on its own
  // -------------------------------------------------------------------------

  /**
   * mpv started a playlist entry.
   *
   * When it is an entry we preloaded, mpv advanced by itself and the queue has
   * to catch up — this is the gapless transition, observed after the fact.
   */
  private onStartFile(info: MpvStartFile): void {
    if (this.holdsFor(info.playlistEntryId)) {
      this.unnamed!.push({ kind: "start", info });
      return;
    }
    if (info.playlistEntryId === null) return;
    // The track the user moved away from, starting late: following it would undo the move.
    if (this.replacing > 0) return;
    const itemId = this.entryToItem.get(info.playlistEntryId);
    if (!itemId || itemId === this.queue.currentId) return;

    if (!this.queue.itemById(itemId)) {
      // An entry for a track that has left the queue (Clear queue cannot
      // un-append what mpv already holds). It is not ours: follow the queue.
      this.preloadedItemId = null;
      this.preloadedEntryId = null;
      this.failedAwaitingAdvance = null;
      if (this.queue.peekNext() === null) {
        this.queue.next();
        void this.stop();
      } else {
        this.queue.next();
        void this.playCurrent();
      }
      return;
    }

    this.queue.jumpToId(itemId);
    this.preloadedItemId = null;
    this.preloadedEntryId = null;
    // mpv answered the failure by walking into the next entry itself, so the
    // stall handler has nothing to do.
    this.failedAwaitingAdvance = null;
    // Line up the one after this. Failures here must not break playback: mpv is
    // already playing, and a missing preload only costs the next gap.
    void this.refreshPreload().catch(() => undefined);
    this.publish();
  }

  /**
   * A file ended.
   *
   * A failure is marked on the item so the queue panel keeps showing it after
   * the toast is gone, counted so a run of them produces one message rather
   * than hundreds (DEC-054), and remembered so a queue that stalls because of
   * it can be restarted. When the queue has run out, playback stops here
   * rather than leaving a stale "playing" state.
   */
  private onEndFile(info: MpvEndFile): void {
    if (this.holdsFor(info.playlistEntryId)) {
      this.unnamed!.push({ kind: "end", info });
      return;
    }
    if (info.reason === "error" && isAudioOutputFailure(info.error)) {
      // Not the file's fault and not the file's problem: mpv could not open
      // the audio output. Marking the track failed here would blame a track
      // that is perfectly fine, and counting it toward PLAYER-10's run would
      // eventually stop a queue for a reason that has nothing to do with it.
      void this.recoverFromAudioFailure();
      return;
    }
    if (info.reason === "error") {
      const failedId = this.entryToItem.get(info.playlistEntryId ?? -1) ?? this.queue.currentId;
      if (failedId) {
        const item = this.queue.itemById(failedId);
        this.queue.markFailed(failedId, failureWords(info.error ?? null));
        this.failures.record({ title: item?.title ?? "", reason: info.error ?? null });
        this.failuresInARow += 1;
        this.failedAwaitingAdvance = failedId;
        // mpv may have said it was idle *before* sending this. `idle-active`
        // only fires on change, so no second event is coming to prompt the
        // recovery — the level has to be read here instead.
        if (this.player.isIdle) this.onPlayerIdle();
      }
      this.publish();
      return;
    }
    // A track that played to its end: the run of failures is over.
    if (info.reason === "eof") this.failuresInARow = 0;
    if (info.reason === "eof" && this.queue.peekNext() === null) {
      // The end of the queue. mpv will go idle by itself; the queue stays so
      // the panel still shows what was played.
      this.queue.next();
    }
    this.publish();
  }

  /**
   * mpv ran out of things to play (PLAYER-10).
   *
   * Only interesting when a failure is outstanding. mpv goes idle for plenty
   * of innocent reasons — it is idle before the first track of the session, and
   * again after the queue ends or playback is stopped — and taking any of those
   * as a cue to start playing would be an app that plays music nobody asked
   * for. A failure with no answer from mpv is the one case where the silence
   * means something is stuck.
   */
  private onPlayerIdle(): void {
    if (this.unnamed !== null && this.unnamed.length > 0) {
      this.unnamed.push({ kind: "idle" });
      return;
    }
    const failedId = this.failedAwaitingAdvance;
    if (failedId === null) return;
    this.failedAwaitingAdvance = null;
    // mpv did move on after all, and this idle is about something else.
    if (failedId !== this.queue.currentId) return;
    void this.advanceAfterFailure();
  }

  /**
   * Exclusive output or a chosen device was not available (PLAYER-11, DEC-055).
   *
   * A ladder, taken one rung per failure, because the two causes are told apart
   * by what is left to try rather than by anything mpv says: exclusive output
   * fails when another application holds the device, and a device fails when
   * its interface has been unplugged. Both surface as the same
   * "audio output initialization failed".
   *
   * Every rung falls back and **retries the same track** rather than skipping
   * it — the track was never the problem — and says so, because a player that
   * silently stopped being bit-perfect is exactly what DEC-055 exists to
   * prevent. The last rung has nothing left to try, so the failure is a real
   * one and goes to PLAYER-10's path.
   *
   * None of this overwrites what the user asked for. An interface that is
   * asleep now may be back in a minute, and the next player start tries it
   * again.
   */
  private async recoverFromAudioFailure(): Promise<void> {
    const audio = this.player.getSnapshot().audio;
    const fallback = async (settings: Partial<AudioSettings>, message: string) => {
      await this.player.setAudioSettings(settings, { remember: false });
      this.emitNotice({ kind: "audio-fallback", message, count: 0, stopped: false });
      await this.playCurrent();
      this.publish();
    };

    try {
      if (audio.activeExclusive) {
        await fallback(
          { exclusive: false },
          "Exclusive output was not available - playing through the shared device.",
        );
        return;
      }
      if (audio.activeDevice !== SYSTEM_DEFAULT_DEVICE) {
        await fallback(
          { device: SYSTEM_DEFAULT_DEVICE },
          "The selected audio device is not available - playing through the system default.",
        );
        return;
      }
    } catch (error) {
      await this.stop().catch(() => undefined);
      this.emitNotice({
        kind: "player-unavailable",
        message: (error as Error).message,
        count: 0,
        stopped: true,
      });
      return;
    }

    // Shared output on the system default already failed: there is nothing
    // left to fall back to, so this is a genuine failure of this track.
    const failedId = this.queue.currentId;
    if (failedId) {
      const item = this.queue.itemById(failedId);
      this.queue.markFailed(failedId, failureWords("no audio output"));
      this.failures.record({ title: item?.title ?? "", reason: "no audio output" });
      this.failuresInARow += 1;
      this.failedAwaitingAdvance = failedId;
      if (this.player.isIdle) this.onPlayerIdle();
    }
    this.publish();
  }

  // ------------------------------------------------------------------------
  // Audio output (PLAYER-11, DEC-055)
  // ------------------------------------------------------------------------

  listAudioDevices() {
    return this.player.listAudioDevices();
  }

  /** A deliberate choice, so it is remembered and re-tried after a restart. */
  async setAudioSettings(settings: Partial<AudioSettings>): Promise<void> {
    await this.player.setAudioSettings(settings, { remember: true });
    this.publish();
  }

  private async advanceAfterFailure(): Promise<void> {
    try {
      const upcoming = this.stillWorthTrying() ? this.queue.next() : null;
      if (!upcoming) {
        await this.stop();
        // Now, not when the coalescing window closes: the message has to
        // arrive with the silence it is explaining.
        this.failures.stopped();
        return;
      }
      await this.playCurrent();
    } catch (error) {
      // The player itself is gone, which is a different thing from a file that
      // will not play and gets said differently (PLAYER-03's risk note).
      await this.stop().catch(() => undefined);
      this.failures.flush();
      this.emitNotice({
        kind: "player-unavailable",
        message: (error as Error).message,
        count: 0,
        stopped: true,
      });
    }
  }

  // -------------------------------------------------------------------------
  // Transport
  // -------------------------------------------------------------------------

  async next(): Promise<void> {
    this.failuresInARow = 0;
    const upcoming = this.queue.next();
    if (!upcoming) {
      await this.stop();
      return;
    }
    await this.playCurrent();
  }

  /**
   * Previous, or restart — the queue decides which (PLAYER-04's rule).
   */
  async previous(): Promise<void> {
    this.failuresInARow = 0;
    const position = this.player.getSnapshot().playback.positionSeconds;
    const result = this.queue.previous(position);
    if (result.action === "none") return;
    if (result.action === "restart") {
      await this.player.seek(0);
      this.publish();
      return;
    }
    await this.playCurrent();
  }

  async jumpTo(index: number): Promise<void> {
    if (!this.queue.jumpTo(index)) return;
    await this.playCurrent();
  }

  async jumpToId(id: string): Promise<void> {
    this.failuresInARow = 0;
    if (!this.queue.jumpToId(id)) return;
    await this.playCurrent();
  }

  // -------------------------------------------------------------------------
  // Editing while playing
  // -------------------------------------------------------------------------

  async removeFromQueue(id: string): Promise<void> {
    const wasCurrent = this.queue.currentId === id;
    const { removed, nextToPlay } = this.queue.removeById(id);
    if (!removed) return;
    if (nextToPlay) {
      // The playing track was removed; the successor takes over immediately.
      await this.playCurrent();
      return;
    }
    // The playing track was removed and nothing follows it (Repeat One would only
    // loop the removed track): stop, rather than play on with nothing marked current.
    if (wasCurrent || this.queue.isEmpty) {
      await this.stop();
      return;
    }
    await this.refreshPreload();
    this.publish();
  }

  async moveInQueue(fromIndex: number, toIndex: number): Promise<void> {
    if (!this.queue.move(fromIndex, toIndex)) return;
    await this.refreshPreload();
    this.publish();
  }

  /**
   * Clear the queue; the playing track keeps playing (BAR-8).
   *
   * The entry already appended is taken back out of mpv's playlist; if mpv has
   * already started it, `onStartFile` recognises the stale entry instead.
   */
  async clearQueue(): Promise<void> {
    if (this.queue.currentId === null) {
      this.queue.clear();
      await this.stop();
      return;
    }
    this.queue.clearExceptCurrent();
    this.preloadedItemId = null;
    await this.refreshPreload();
    this.publish();
  }

  // -------------------------------------------------------------------------
  // Order (PLAYER-07's controls drive these)
  // -------------------------------------------------------------------------

  async setShuffle(on: boolean): Promise<void> {
    this.queue.setShuffle(on);
    await this.refreshPreload();
    this.publish();
  }

  async setRepeat(mode: RepeatMode): Promise<void> {
    this.queue.setRepeat(mode);
    await this.refreshPreload();
    this.publish();
  }

  // -------------------------------------------------------------------------
  // Pass-through transport
  // -------------------------------------------------------------------------

  async pause(): Promise<void> {
    await this.player.pause();
  }

  async resume(): Promise<void> {
    if (await this.playIfUnloaded()) return;
    await this.player.resume();
  }

  async togglePause(): Promise<void> {
    if (await this.playIfUnloaded()) return;
    await this.player.togglePause();
  }

  /**
   * mpv has no file loaded but the queue still names a current track: the player
   * crashed and came back, or every track failed and playback stopped. Play then has
   * to load that track again; flipping the pause of an idle mpv plays nothing.
   *
   * While a tag write has the track released, Play does nothing: loading it would hold
   * the file open under the write, and `reacquire` brings it back afterwards.
   *
   * True when there is nothing more for the caller to do.
   */
  private async playIfUnloaded(): Promise<boolean> {
    const current = this.queue.current;
    if (this.player.getSnapshot().playback.filePath !== null || current === null) return false;
    // Through `jumpToId`, so a failed row and the run of failures both start over.
    if (this.releasedPath !== samePath(current.filePath)) await this.jumpToId(current.id);
    return true;
  }

  async seek(seconds: number): Promise<void> {
    await this.player.seek(seconds);
  }

  async setVolume(volume: number): Promise<void> {
    await this.player.setVolume(volume);
  }

  async setMuted(muted: boolean): Promise<void> {
    await this.player.setMuted(muted);
  }

  async stop(): Promise<void> {
    this.entryToItem.clear();
    this.preloadedItemId = null;
    this.preloadedEntryId = null;
    this.failedAwaitingAdvance = null;
    await this.player.stopPlayback();
    this.publish();
  }

  /**
   * Let go of the loaded file while something rewrites it (HARDEN-04).
   *
   * On Windows a file mpv holds open cannot be replaced, so a tag write to the
   * track that is playing would fail as "in use". When the loaded file is one of
   * `paths`, playback is stopped (the queue is left as it is) and what is needed
   * to carry on is returned; otherwise nothing is touched and the answer is null.
   */
  async releaseFiles(paths: ReadonlySet<string>): Promise<PlaybackRelease | null> {
    const playing = this.player.getSnapshot().playback;
    if (!playing.filePath || !paths.has(samePath(playing.filePath))) return null;
    const release: PlaybackRelease = {
      filePath: playing.filePath,
      positionSeconds: playing.positionSeconds,
      paused: playing.paused,
    };
    this.releasedPath = samePath(release.filePath);
    // A load in flight describes a file that is about to go.
    this.generation += 1;
    await this.stop();
    return release;
  }

  /**
   * Load the file `releaseFiles` let go of again, where it was and as paused as it was.
   * Does nothing when the person has moved on in the meantime (another track, or the
   * queue changed).
   */
  async reacquire(release: PlaybackRelease): Promise<void> {
    this.releasedPath = null;
    const current = this.queue.current;
    if (!current || samePath(current.filePath) !== samePath(release.filePath)) return;
    if (this.player.getSnapshot().playback.filePath !== null) return;
    // Loaded at its position, paused or not, in one command: loading from 0:00 and seeking
    // after would flash the bar to 0:00 and could sound from the start for a moment.
    await this.playCurrent({ seconds: release.positionSeconds ?? 0, paused: release.paused });
  }

  /** For tests and diagnostics: what mpv has been told to play next. */
  get preloaded(): QueueItem | null {
    return this.preloadedItemId ? this.queue.itemById(this.preloadedItemId) : null;
  }
}
