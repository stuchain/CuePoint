---
title: "Clean one playlist a week: match, check, sync"
description: "A small weekly habit for fixing BPM, key, genre and label in your Rekordbox library with CuePoint, one playlist at a time, from match to Reload Tag."
date: 2026-12-21
image: "../../assets/og/default.png"
imageAlt: "The CuePoint card: the pixel mark and the name CuePoint on a violet background."
tags: ["workflow", "clean", "rekordbox"]
---

Fixing the tags on a whole library sounds like a weekend you will never have. Thousands of tracks, half of them with a missing genre, a few with a BPM that is plainly wrong, and some labels spelled three different ways.

The trick is not to do it all at once. Pick one playlist, ideally the one you are about to play, and clean just that. In CuePoint that is four steps, and the [Clean guide](../../guide/clean/) has every detail behind them.

## The four steps

Since CuePoint 1.0.6, a bar of four steps runs along the top of **Clean ▸ Match**: **Pick playlists**, **Match**, **Check** and **Sync and Reload Tag**. The step you are on is marked, finished steps get a green tick, and each step is also a button that takes you back to it. If you lose your place, the bar tells you where you are.

Before you start, sign in to Beatport. While you are signed out, the status strip at the bottom of the window shows a **Sign in to Beatport** button, and the Match button reads **Sign in to match**.

## Step 1: pick a playlist

The Playlists list has one row for every Rekordbox playlist. Each row shows how many tracks it has and **In your files**: a green **Synced** with the day it was written, or a muted **Not yet**. That column is your progress chart for this habit. Every week, one more row turns green.

Tick the playlist you want and press **Match 1 playlist**. The box above the list narrows it by name, which helps when you have hundreds.

**Start small.** The guide suggests matching one playlist first, so you see how matching behaves on your music before you trust it with more.

## Step 2: let it match

Matching runs in the background, and you can keep working elsewhere. The playlist shows its own progress bar and an estimate of the time left, and the status strip has a **Stop** button.

A track already matched or decided is skipped, so matching a playlist that shares tracks with last week's does not look anything up twice. If you stop partway, the search shows in **Past matches** with **Resume**, which carries on with only the tracks it had not reached.

## Step 3: check what it found

When the match ends, CuePoint opens the playlist's Review. Under the step bar, **What's left** counts the tracks **not looked up yet**, **to check**, **ready to sync** and with **no match**. Each count is a button that takes you straight there.

The table lists the lowest match first, so the tracks that most need your eyes sit at the top. **Match** says how sure the match is, and **Key** and **Genre** show the change as old → new. A track CuePoint was sure about is already **Confirmed**; the ones marked **To check** are where your judgment comes in.

Click a row to open its side panel, which lines up your track against every Beatport candidate with the differences marked. A few keys make this fast:

- **N** jumps to the next track still to check.
- **Left** and **Right** pick a candidate, or **1** to **9** by its number.
- **Enter** uses the picked match and moves on.
- **Backspace** leaves the track out.

Not sure? Press the ▶ to hear Beatport's short sample. When the remaining matches all look right, **Confirm N ticked** confirms them in one go.

The rule is simple: a ticked track is synced, an unticked one is left out. Ticking changes nothing yet.

## Step 4: sync and Reload Tag

Nothing is written before Sync. Press **Sync to files…** and the Sync window shows exactly what would change: tick **BPM**, **Genre**, **Label**, **Year** and, if you like, **Key** in the style you use. Each shows how many files it would change, and **See every change** lists the before and after of each file.

Two options make this a safe weekly habit:

- **Only fill empty values** leaves alone anything your files already hold, so you only add what is missing.
- **Comment** writes a short text, **ok** to start with, into each file's comment tag, so you can see in Rekordbox which files were synced.

If some ticked tracks are still to check, the window warns you and offers **Leave them out**. Press **Sync N files**, and the old values are recorded first, so **Undo this sync** can put everything back, from the window or from Activity.

Then go to Rekordbox, select those tracks, right-click and choose **Reload Tag**. Until you do, Rekordbox keeps showing the old values.

## Keep the habit small

One playlist a week adds up quickly, and the playlists you play most get cleaned first. When a few playlists are matched and checked but not synced yet, **Sync all checked** on the Playlists list does them in one window.

If you would rather send changes back through Rekordbox's XML instead of the files, our post on [taking your changes back to Rekordbox](../take-your-changes-back-to-rekordbox/) covers that route. And before a gig, [a quick library check](../a-library-check-before-every-gig/) catches missing files too.

Questions and ideas are welcome as [issues on GitHub](https://github.com/stuchain/CuePoint/issues).
