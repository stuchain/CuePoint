---
title: "What's new in CuePoint 1.0.4: Following and more"
description: "CuePoint 1.0.4 adds Following to Discover, suggests what plays well next, finds missing files in a folder and writes M4A tags with a full undo."
date: 2026-12-07
image: "../../assets/og/default.png"
imageAlt: "The CuePoint card: the pixel mark and the name CuePoint on a violet background."
tags: ["release", "update", "discover"]
---

CuePoint 1.0.4 came out on 17 November. Unlike the three small updates before it, this one adds things you will notice: a way to follow artists and labels, a short list of tracks that play well next, help finding missing files, and M4A support in Save to files. It also fixes the problems people reported in 1.0.3.

If you already have CuePoint on Windows or a Mac, installed copies of 1.0.0 to 1.0.3 offer the update on their own. If you have not tried it yet, the [download page](../../download/) has it. Our post on [1.0.1 to 1.0.3](../whats-new-in-cuepoint-1-0-3/) covers the updates before this one.

## Follow artists and labels

Discover has a new **Following** tab. It lists the tracks that the artists and labels you follow have released, newest first, with tracks you already own hidden by default. The tab's label shows how many new tracks are waiting.

The first time you open it, it suggests the names you own the most tracks by, each with its own **Follow** button. Artist and Label pages get a Follow button too, and **Find more to follow**, under the list of names, searches Beatport's artists and labels by name.

A **Show** menu beside the status line picks what the list holds:

- **New since you last looked**
- **Last 7 days**, **Last 30 days** or **Last 90 days**
- **Custom range…**, with From and To days up to a year back

Over a period, every release in it is listed, seen or not, and the ones that came out since you last looked carry a **New** chip. The tab opens on the choice you made last time. Labels list their last 90 days only, and the tab says so when a range reaches further back.

Names now have pictures as well: round for an artist, square for a label, in Following and on the Artist and Label pages. Track tables across Discover also start each title with a small square of its release cover.

The [Discover guide](../../guide/discover/) has the details. Following pairs well with the monthly routine in our post on [digging for new music](../a-monthly-dig-for-new-music/).

## Plays well next

Track details now lists the three library tracks that mix best out of the track you are looking at: the key close on the wheel, a near tempo, then genre and label. Each row shows its key, BPM and short reasons for the pick, and a **Play next** button that puts it after the current track without interrupting it. Double-click a row to play it now.

Tracks already coming up in the queue, the one playing and any played this session are left out, so the list keeps offering something new. It needs a key or a BPM on the track you are looking at, because its picks are about mixing.

## Find missing files in a folder

On **Clean ▸ Missing files**, **Find in a folder…** opens a folder picker and looks through that folder for the missing tracks by file name, using each track's length to tell two files with the same name apart. Found rows say "Found in" and the folder, and **Show ▸ Found file** and **Copy ▸ Found path** take you to where the file is now.

CuePoint does not change the track's path. Pointing Rekordbox at the file is still Relocate in Rekordbox. Our post on [a library check before every gig](../a-library-check-before-every-gig/) shows where this fits.

## Delete past matches

Past matches can now be tidied. Tick runs, or use **More ▸ Delete…**, to remove them from the list. Only the record of those searches goes: every track keeps its match, its corrections and what you decided. A run that is matching, or waiting to resume, cannot be deleted.

## Save to files writes M4A

Since 1.0.0, Save to files skipped M4A, MP4 and M4B files, because Undo could not put their tags back. Undo now records and restores them, including the cover CuePoint adds, so these files are written like the rest. Protected `.m4p` purchases are still not written.

## A calmer app on slow computers

A few fixes make the app steadier, especially on a slow PC:

- **After an update,** the first launch waits on a "Getting your library ready…" screen instead of showing an error.
- **"Database is locked"** no longer appears in Prepare or when ticking a match in Review. If the library really is busy, the app says "The library is busy. Try again in a moment." instead.
- **During a long import, match or analysis,** pages no longer reload every couple of seconds.
- **On Windows,** saves try again for about a second when another program holds the file for a moment, and old copies of the engine no longer pile up in the temp folder.

The player bar also changed a little: it appears when you first play or queue a track, so pages get a bit more room until then. And the player bar and Track details now show the BPM and Genre you set, not Rekordbox's.

## The full list

The [changelog](../../changelog/) has every detail, including the smaller layout fixes for small windows. If something still does not work for you, please tell us as an [issue on GitHub](https://github.com/stuchain/CuePoint/issues).
