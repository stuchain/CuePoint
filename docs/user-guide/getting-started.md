# Getting Started

This guide takes you from installing CuePoint to a first set of confirmed, checked tracks.

## System requirements

- **Windows**: Windows 10 or newer, 64-bit (x64).
- **Mac with an Apple chip (M1 or later)**: macOS 15 or newer.
- **Intel Mac**: macOS 15 or newer.
- **Linux**: experimental, with no built-in player.
- **Your library**: a Rekordbox collection exported as XML, up to 50,000 tracks.

The [Support Policy](support-policy.md) has the detail, and [Performance](performance.md) says how long a library of that size takes.

## Install

Download the installer for your system from [GitHub Releases](https://github.com/stuchain/CuePoint/releases). The requirements above are the supported systems.

- **macOS**: open the DMG, drag CuePoint to Applications, and open it from there. Use the Apple Silicon download on a Mac with an M-series chip and the Intel download on an Intel Mac. Apple menu > About This Mac shows which you have.
- **Windows**: run the installer and follow the steps. Start CuePoint from the Start menu.
- **Linux**: make the AppImage executable with `chmod +x <file>.AppImage`, then run it. The Linux build is experimental and has no bundled player.

**Linux on Ubuntu 24.04 or later:** the AppImage may close at once with a message about the sandbox or a "setuid sandbox", because Ubuntu blocks the user namespaces that Chromium's sandbox needs. Either give CuePoint an AppArmor profile that allows them, or, at your own risk, start it without the sandbox. For the profile, save the text below as `/etc/apparmor.d/cuepoint` (use the real path of your AppImage), then run `sudo apparmor_parser -r /etc/apparmor.d/cuepoint`:

```
abi <abi/4.0>,
include <tunables/global>
profile cuepoint /home/you/Applications/CuePoint-*.AppImage flags=(unconfined) {
  userns,
  include if exists <local/cuepoint>
}
```

To start without the sandbox instead, run the AppImage with `--no-sandbox`. That removes an operating system protection, so prefer the profile.

If macOS says the app is damaged or cannot be opened, the build is unsigned. Run `xattr -cr /Applications/CuePoint.app` in Terminal and open it again. You do this for the first download only. Windows builds are unsigned too, so SmartScreen may warn you: choose **More info**, then **Run anyway**.

This is the only time you need to do that. After the first install, CuePoint finds and installs new versions itself on Windows and Mac, and your library stays where it is. See [Updates](updates.md). On Linux, you download new versions yourself.

## First run

A new install opens **Get started**, a panel on the right where Track details usually is. It has six steps, and each ticks by itself when it is true; you never tick one:

1. **Import your Rekordbox file.** In Rekordbox choose **File > Export Collection in xml format** and save it to Downloads. Then drop `rekordbox.xml` on the panel or press **Choose the file...**. **Windows** and **Mac** change only where the menu is. CuePoint never writes to Rekordbox; it changes your music files only when you press **Sync to files**, and you can undo it. This step cannot be skipped.
2. **Sign in to Beatport.** Needed to match. Skipping it means matching and Discover do not work.
3. **Match one playlist.** The panel suggests a small playlist (10 to 40 tracks) with the most tracks not looked up yet, and says how many tracks it has and how many have no key. **Match this playlist** starts the same match as Clean's **Match ticked playlists** (while you are signed out of Beatport the button reads **Sign in to match** and opens the sign-in first); **Pick another** lets you choose a different playlist. The step is done when that playlist has a match.
4. **Check the matches.** Done when that playlist has nothing left **To check**.
5. **Sync into your files.** Done when a **Sync to files** that wrote at least one file has finished. **Not now, keep everything in CuePoint** skips it.
6. **See it in Rekordbox.** In Rekordbox select the playlist's tracks and choose **Reload Tag**, then press **I see them in Rekordbox**. **Export to Rekordbox** is the other way, a new file for Rekordbox's Imported Library.

The step to do is open, with a short card that explains one of CuePoint's words (Rekordbox file, Beatport sign-in, Match, To check and Confirmed, Sync, Reload Tag). **Show me** dims the page and outlines the real button (it opens the page first, on the playlist's review for steps 4 and 5, or says where to go if the button is not there); **Got it**, **Esc**, pressing the button or going to another page ends it. Every step but the first has a quiet skip. The panel counts "N of 6" steps done or skipped, and **Then try** links to the key wheel, to planning a Set on Prepare and to digging on Discover. **Skip all, I know CuePoint** skips every step but Import (with no library it only hides the panel). When all six are done or skipped the guide is finished for good.

**Hide** closes the panel and Track details comes back; so do **Details** in a page's header and **Ctrl+I**. The queue, when it is open, takes the column over the panel. While the guide is not finished the sidebar shows **Get started N/6** above Settings, and clicking it opens the panel again, as does **Help > Getting started**. **Help > Words CuePoint uses** lists every word the cards explain, plus Key, Set, Collection, Dig and Wantlist. If you finished the old four-screen tour before this version, the panel does not open by itself and the sidebar has no entry, but Help still opens it.

On a new install CuePoint also picks a size for your screen: Small (1.25×) on a screen shorter than 860 pixels, Medium (1.5×) otherwise. Change it in **Settings > Appearance** or **View > Size**.

If you updated from an earlier version, CuePoint shows one note the first time you start it, **What changed**. It says that CuePoint is now Medium size (1.5×) with **Change size** (only if you never chose a size), and that keys now come only from Beatport, with how many of your tracks have a key and **Match tracks...**. It does not appear again.

### 1. Export your collection from Rekordbox

In Rekordbox, choose **File > Export Collection in xml format** and save the file somewhere easy to find. **Help > How to get your Rekordbox file** shows the same steps.

### 2. Import it

1. Open CuePoint and go to **Library**.
2. Choose **Import a Rekordbox file...** and pick the XML file.
3. Your tracks and playlists appear when the import finishes. The status strip at the bottom shows its progress, and **Activity** in the status strip lists each step.

CuePoint then checks, in the background, that your files are where Rekordbox says they are.

### 3. Match on Beatport

1. Go to **Clean**.
2. Clean opens on **Playlists**, step 1 of 3 (**Tick playlists**). Tick the playlists you want (or **All tracks** to match everything) and press **Match N playlists**. When it ends, a **Review** opens for each playlist (step 3, **Check and sync**). Later, come back here and do the same.

Matching runs in the background, so you can keep working. Tracks CuePoint is certain about are confirmed for you. The rest are marked **To check** in the review that opens when the match ends.

### 4. Check the matches

1. When a match ends on Clean, it opens **Review** for each playlist: a plain table with your track, the Beatport match (the part that differs is marked) and a tick. **Confirmed** tracks start ticked; tracks with **No match** cannot be.
2. **Untick** a track to leave it out. Click a row to open a side panel on the Beatport candidates: **Use this match** picks another one, **Search Beatport** looks for it yourself, **None of these, leave it out** unticks it. **Up** and **Down** move along the table, **Enter** plays a track, **Ctrl+Space** ticks it (**Space** plays or pauses, as on every page) and **Esc** closes the panel.
3. Press the green **Sync to files…** at the bottom right. Choose which values go into the files (BPM, Genre, Label, Year, Key), look at **See every change**, then **Sync N files** (it reads **Nothing to sync** when no file would change). Nothing is written before that, and **Undo this sync** puts the files back.

### 5. Beatport's values

Syncing copies the values of the Beatport matches you left ticked into your own values and then into the files, in one recorded step. The key needs no choice beyond its tick: a confirmed match gives it, and a key you typed yourself is never replaced. Rekordbox's values stay underneath, and you can undo any change from the track's History.

CuePoint never deletes or moves tracks or files, and never writes to your Rekordbox file.

## Good habits

- **Start small.** Match one playlist first, so you see how matching behaves on your music.
- **Review before you apply.** Look at each candidate beside your track before you correct it.
- **Find a track fast.** Press **Ctrl+K** to search your whole library (**Enter** opens a result in the Library, **Shift+Enter** plays it), or **Ctrl+F** to search the table in front of you. All shortcuts are in [The CuePoint window](the-window.md#keyboard-shortcuts).
- **Save your work.** **Save review list as a file…** on the Clean page saves the list as a spreadsheet or JSON. To put your values into the audio files, see [Syncing to files](library.md#syncing-to-files); Rekordbox shows them after **Reload Tag**.

## CLI quick start

The command line works on an XML file directly:

```bash
python main.py --xml "collection.xml" --playlist "My Playlist"
```

Optional flags:

- `--output-dir PATH` sets where the output goes. The default folder is `Documents/CuePoint_Output` on Windows, macOS and Linux.
- `--preflight-only` (or `--dry-run`) runs the preflight checks and exits.
- `--run-summary-json PATH` writes the run summary as JSON.
- `--preflight-report PATH` writes the preflight report as JSON.

## Configuration examples

Settings live in `~/.cuepoint/config.yaml`. These are some of the keys (the desktop app keeps whether you have seen the guide in its own storage, not here):

```yaml
product:
  preflight_enabled: true
  last_xml_path: ""
  last_output_dir: ""
  default_playlist: ""

run_summary:
  write_json: true
  json_path: ""
```

## Help and privacy

Use **Help > Privacy** to open Settings → Privacy, where the data-handling controls are; its **What a report contains** button explains what a report carries and has a **Privacy details** link.

If something goes wrong, see [Troubleshooting](troubleshooting.md) and the [FAQ](../faq/index.md). You can also [report an issue](https://github.com/stuchain/CuePoint/issues) or ask in [Discussions](https://github.com/stuchain/CuePoint/discussions).

## Next steps

- [Your library](library.md): importing, browsing and Track details.
- [Keys](keys.md): the keys in your playlists, Collections and Sets.
- [Clean](clean.md): matching and review in detail.
- [The CuePoint window](the-window.md): the sidebar, the status strip and shortcuts.
