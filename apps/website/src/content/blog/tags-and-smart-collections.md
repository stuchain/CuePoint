---
title: "Tag your tracks once, let Smart Collections sort them"
description: "A workflow for organizing a DJ library in CuePoint: tag tracks by role and mood, save filters as Smart Collections, and send the ones you need to Rekordbox."
date: 2026-11-30
image: "../../assets/og/default.png"
imageAlt: "The CuePoint card: the pixel mark and the name CuePoint on a violet background."
tags: ["workflow", "organization", "library"]
---

Folders and playlists are fine until a track belongs in three of them. An opener that also works as a closer, a peak-time tune that doubles as a warm-up builder at a slower club. Copy it into every playlist and keeping them in step becomes a job of its own.

There is a calmer way: describe each track once, and let saved filters do the sorting. In CuePoint that means tags and Smart Collections. This post shows a simple routine built on both, from the [organizing guide](../../guide/organization/).

## Step 1: tag what a track is for

A tag is a word you put on a track, such as Peak-time, Opener or Needs a trim, and then filter by. A track can carry as many as you like.

Add one from the selection bar's **Organize ▸**, a track's right-click menu, or Track details. Typing a name that does not exist yet offers to make it, so you can build your vocabulary as you go.

A few kinds of tags work well together:

- **Role in a set:** Opener, Builder, Peak-time, Closer.
- **Feel:** Warm, Dark, Vocal, Tool.
- **To do:** Needs a trim, Check the intro.

Select several tracks and the action applies to all of them, so tagging a fresh batch is quick. A change over more than a handful asks first and says how many.

## Step 2: keep the vocabulary tidy

Tags drift. Sooner or later you will have both "Peak Time" and "Peak-time". The **Tags…** button beside the filter bar is where you tend them: rename, recolor, give a tag a category, merge two into one, or delete one.

Merging takes one tag off and puts the other on, everywhere at once, then removes the one you merged away. Every tag shows how many tracks carry it, and deleting or merging says so before it happens.

## Step 3: save the questions you keep asking

A Smart Collection is a saved filter. Build a filter in the bar above the table, for example tag is Peak-time, BPM between 122 and 126, rated 4 or more, and choose **Save as Smart Collection…**.

The best part is that it keeps asking. A track you import next month that matches the rules appears in it without you doing anything, and a track that stops matching leaves. A few that are worth having:

- **Warm-up in range:** tag is Opener, with the BPM range you like to start at.
- **Peak shortlist:** tag is Peak-time, rated 4 or more.
- **Still to fix:** tag is Needs a trim.

Open one and its rules load into the filter bar, so you can see what it asks and change it. If you change the rules, the bar says "modified, not saved", and you choose whether to update the Smart Collection, save a second one, or keep it as an ordinary filter. Nothing is decided for you.

## Step 4: freeze a moment when you need one

Sometimes you want a fixed list, like the exact tracks you played last weekend. **Freeze…** turns what a Smart Collection matches right now into an ordinary Collection. The frozen copy stops changing, and the Smart Collection carries on.

For a running order with chapters and planned times, a Set is the better tool. Our post on [planning a set with Prepare](../plan-a-dj-set-with-prepare/) covers that.

## Step 5: send the useful ones to Rekordbox

Tags stay in CuePoint: Rekordbox's XML has nowhere to put them. The trick is the Smart Collection. Make one whose rule is the tag, and tick it in **Export to Rekordbox…**. It goes into the new XML file as a playlist, with the tracks it matches at that moment. Our [export post](../take-your-changes-back-to-rekordbox/) walks through the rest.

## One thing to keep in mind

CuePoint backs up your library database, and **Settings → Backups** makes one on request and restores one. Those backups are the only copy of this work: a track can be re-imported from Rekordbox, but a tag, a rating, a note or a Collection cannot be recovered from anything else. Making one before a big reorganization is a good habit.

Questions and ideas are welcome as [issues on GitHub](https://github.com/stuchain/CuePoint/issues).
