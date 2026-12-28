---
title: "What's new in CuePoint 1.0.5 to 1.0.7"
description: "A dancing crowd, a Get started guide, keys from your files, safer matches and Windows updates that install again: the three updates since 1.0.4."
date: 2026-12-28
image: "../../assets/og/default.png"
imageAlt: "The CuePoint card: the pixel mark and the name CuePoint on a violet background."
tags: ["release", "update"]
---

December brought three updates: 1.0.5 on 10 December, 1.0.6 on 18 December and 1.0.7 on 23 December. Between them they add a pixel crowd, a guide for new users and a clearer way through matching, and 1.0.7 fixes 121 bugs found in a full check of the app.

Our post on [1.0.4](../whats-new-in-cuepoint-1-0-4/) covers the update before these. The [download page](../../download/) has the newest version.

## One thing to do on Windows

**If you are on Windows with 1.0.5 or 1.0.6, download 1.0.7 yourself, once.** The updater in those two versions cannot install it: **Restart now** leaves the old version in place, and CuePoint then offers **Download**. Get the installer that way or from the download page and run it over your current version. Your library and settings stay, and later updates install by themselves again.

Macs, and Windows copies on 1.0.0 to 1.0.4, offer the update on their own.

## A dancing crowd (1.0.5)

The crowd button on the player bar opens the **Party view**: a pixel club that fills the window, with a packed crowd and a DJ, in your theme's colors, dancing to the track that is playing. They sway when it is quiet, bob when the kick comes in and jump on the beat when it is loud, freeze at a sudden break and cheer at a new track. If the sound clips, the front row covers its ears.

The beams brighten on the beat, the floor glows on the drop, and the booth screen shows the title, the BPM and a beat counter. A **Full screen** button fills the screen with the club. The player only measures the sound; it never changes it. To turn the crowd off, use **Settings → Motion → Dancing crowd**.

## A Get started guide (1.0.6)

A new install now opens **Get started** in the right column, with six steps that tick off as you do them: import your Rekordbox file, sign in to Beatport, match one playlist (it suggests a small one), check the matches, sync into your files, and see the result in Rekordbox. **Show me** outlines the real button for each step.

**Hide** puts it away and leaves **Get started** in the sidebar with your progress, and **Help > Words CuePoint uses** lists the terms the app uses.

## A clearer way through matching (1.0.6)

Clean's Match now has a bar of four steps, **Pick playlists**, **Match**, **Check** and **Sync and Reload Tag**, and a **What's left** line in each review that counts what is still to look up, check or sync. Each count is a button that takes you there. Our post on [cleaning one playlist a week](../clean-one-playlist-a-week/) walks through the whole routine.

While you are signed out, the status strip shows a **Sign in to Beatport** button, so signing in is one click from anywhere.

## Smaller things you will notice (1.0.6)

- **A grouped sidebar with keys.** Pages sit under **Your library** and **Sets and new music**, and **Ctrl+1** to **Ctrl+6** open them (**Cmd** on a Mac).
- **Keys from your files.** A track with no Beatport match shows the key from your file with a small **?**, and checked keys have a **✓**. Only checked keys are written to files and exports.
- **Fit in words.** Prepare's Fit column says **OK**, **Key**, **Tempo** or **No key** instead of a dot.
- **Rate and Favorite in sight.** Track details has five stars and a heart, and the Library selection bar has **Rate ▾** and a heart.
- **Plain font.** **Settings → Appearance → Plain font** sets buttons, tabs and the sidebar in a plain typeface, while titles stay pixel.

## Safer matches (1.0.7)

The biggest part of 1.0.7 is matching that asks before it guesses. Matches that could write a wrong key without asking now wait for your review:

- another DJ's remix, or the original, when the remix you named is not on Beatport;
- a title that is only part of yours, such as "Son of Sun" taken for "Sun";
- a different part or volume, such as Part I for Part II;
- an artist who only shares one word with yours.

Asking for a Dub, VIP or Radio Edit now gets that mix when it exists, and titles in Cyrillic, Greek, Japanese and other scripts can now match.

## Your work stays put (1.0.7)

- **Ratings and Collections stay with the right file** when Rekordbox renumbers its tracks.
- **Smart Collections and saved filters that use "In playlist"** survive a refresh.
- **The player does what you asked.** Play Next, reordering the queue and pressing Pause while a track loads now behave as expected.

## The full list

The [changelog](../../changelog/) has every detail for each version. If something still does not work for you, please tell us as an [issue on GitHub](https://github.com/stuchain/CuePoint/issues).
