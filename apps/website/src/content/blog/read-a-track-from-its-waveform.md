---
title: "Read a track before you play it, with waveforms"
description: "Where CuePoint draws waveforms, what the colors and lines mean, how loudness helps you plan a mix, and how to pause or redo the analysis."
date: 2026-12-14
image: "../../assets/og/default.png"
imageAlt: "The CuePoint card: the pixel mark and the name CuePoint on a violet background."
tags: ["how-to", "waveforms", "player"]
---

A waveform tells you a lot about a track before you hear a note: how long the intro runs, where the breakdown sits, where the drop lands.

CuePoint draws a waveform for every track whose file it can find, from the audio itself. This post walks through where you see them, how to read them, and the one number that comes with them: loudness. The [waveforms guide](../../guide/waveforms/) has every detail.

## Where they show up

There are four places, each showing the whole track at once with a line where playback is:

- **The player bar.** The playing track's waveform fills the space between the two times, and it is how you seek. Click anywhere to jump there, or drag across it and let go. The part already played is dimmed.
- **Track details.** The selected track's waveform sits under its title, with its hot cues, memory cues, loops and beat grid. It is a picture unless that track is the one playing, so clicking it never starts playback by surprise.
- **The Library.** **Columns…** offers a **Waveform** column, hidden until you choose it. It is a quick way to spot long intros down a whole playlist.
- **Prepare.** **View ▾ → Show transition strip** draws an entry's waveform beside the next one's, so you can see how one track ends and the next begins.

## The zoomed waveform

While a track plays, a full-width strip sits just above the player bar. It shows about 8 seconds either side of the playhead, which stays in the middle while the music scrolls past.

Scroll the mouse wheel over it to zoom: up zooms in, down zooms out, from 4 to 64 seconds across, and CuePoint remembers your choice. Thin lines mark every beat and stronger ones every bar, taken from the track's Rekordbox beat grid. A track without a grid shows no lines, because CuePoint never guesses one.

The waveform button on the player bar hides or shows the strip, and so does **Settings → Waveforms → Zoomed waveform above the player**.

## What the colors mean

**Settings → Waveforms → Colors** offers two looks:

- **Three bands** draws the lows in blue, the mids in amber over them and the highs in white over those, layered the way Rekordbox's three-band view is. A kick-heavy section is wide and blue; hats and air show as white on top.
- **One color** draws the whole sound in a single color.

On top of the waveform, a colored line with a lettered flag is a hot cue, A to H, in the color Rekordbox gave it. A thin line without a flag is a memory cue, and a tinted stretch is a loop. Settings shows a preview using the track in the player, so you can judge the look on music you know.

Those cues, loops and grids are Rekordbox's own, read on every import and refresh. CuePoint shows them and never changes them. To move a cue, move it in Rekordbox and refresh.

## Loudness, for smoother mixes

The pass that draws a waveform also measures how loud the whole track is. You will find it in three places:

- **Track details**, under the waveform, as a line like "Loudness −8.4 LUFS · Peak −0.3 dBFS".
- **The Library**, as a **Loudness** column you can add from **Columns…**.
- **Prepare's transition strip**, where the words between the two halves say how much louder or quieter the next track is, such as "+2.1 LU".

LUFS is loudness as you hear it: closer to zero is louder. The peak is the single highest sample in the file, so a peak at or next to 0.0 dBFS means the track was mastered to the top. LU is a difference, so "+2.1 LU" is the jump you would hear when you mix from one track to the next. Spotting that in advance tells you where to ride the gain.

CuePoint never turns a track up or down for its loudness, and never writes it to your files or to Rekordbox. The number is there to read; the gain stays with you and the mixer.

## How the analysis runs

You do not need to start anything. After every import, refresh or file check, CuePoint analyzes each file it found, in the background and at low priority, so playback and browsing are not held up. Tracks in your Sets come first, then your Collections, then the rest. A track you play or select while it waits jumps the queue.

The status strip counts the progress, and hovering it gives the rate and the time left. After the first pass, only new and changed files are analyzed.

If you need the computer for something else, pause it from the status strip or from **Settings → Waveforms**. It stays paused, even after a restart, until you resume, and it carries on where it stopped. **Statistics ▸ Health** shows how many tracks are analyzed, waiting or failed.

## Where the data lives

Waveforms are kept in their own file beside your library. It is left out of backups because it can always be made again from your files. If you ever want to start over, **Settings → Waveforms → Disk space → Delete waveform data…** removes it and analyzes the library again. Your cue points, beat grids and everything else stay untouched.

Questions and ideas are welcome as [issues on GitHub](https://github.com/stuchain/CuePoint/issues).
