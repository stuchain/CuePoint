# The CuePoint window

CuePoint's window is one frame that stays put while you move around it. The
page you are on changes; everything around it does not.

## What is on screen

| Region | Where | What it does |
| --- | --- | --- |
| Menu bar | Top | CuePoint's one menu bar: File, Edit, View, Go and Help (see [The menu bar](#the-menu-bar)) |
| Sidebar | Left | The CuePoint logo, a **Search** button (see [Searching](#searching)), then the pages in two groups, **Your library** and **Sets and new music**, with **Settings** pinned at its foot; collapses to an icon rail |
| Page | Middle | Whatever you are working on |
| Track details | Right | Details for a selected track, with the Camelot wheel's button beside its key (see [The Camelot wheel](#the-camelot-wheel)); opens with a selection, can be resized or closed |
| Status strip | Bottom | Whether CuePoint is ready and what is running in the background |

The window remembers how you leave it. Collapse the navigation, resize or close
Track details on a page, and it will look the same the next time you open CuePoint. It
also reopens on the page you were last using.

## Navigating

The sidebar lists the pages available to you, with the CuePoint logo and name and the
collapse button in a row that stays at its top (click the logo or name to go home, to
the Library). The pages sit in two groups under small labels: **Your library** (**Library**, **Clean**,
**Keys** and **Statistics**) and **Sets and new music** (**Prepare** and **Discover**), with
**Settings** apart at the foot. Each page is one line, its name, with its key muted at the right
(**Ctrl 1** to **Ctrl 6**, and **Ctrl ,** for Settings; **⌘** on a Mac). When the sidebar is collapsed, the labels give way to a thin line between the two groups and the keys move into the tooltip: rest the
pointer on an icon, or Tab to it, for a tooltip with its name and what it is for; open, the
name is on screen and a screen reader reads what it is for:
**Library** "Your Rekordbox tracks", **Clean** "Match on Beatport, find missing files and duplicates",
**Keys** "The keys in your playlists, Collections and Sets", **Discover** "Find new music",
**Prepare** "Plan a set", **Statistics** "See what you play most and how your library is made up" and **Settings** "Look, sound, accounts". Your Collections
are not a page of their own: they are the tree in the Library's left pane. **Keys**
follows **Clean** (see [Keys](keys.md)). When the window is too short for every page, only the
list of pages scrolls; the logo stays put. **Settings** is pinned to the bottom, under a thin line.

Until you import a Rekordbox file, **Clean**, **Keys**, **Discover**,
**Prepare** and **Statistics** are dimmed, with one line above them reading "Import your
library to use these". They still open: they just have nothing to show yet. They light up on their
own after the first import.

**Library** is where your Rekordbox file lives — see
[Your library](library.md). **Clean** is where it is matched on Beatport and
kept tidy — see [Clean](clean.md). **Discover** finds new music on Beatport — see
[Discover](discover.md). **Prepare** is where a set is planned as a running
order, and it reopens on the Set you had open — see [Prepare](prepare.md). On
Prepare, selecting an entry adds **In this Set** to Track details, above the
track's own details. **Statistics** follows Prepare and shows what you play most and how your library is made up — see [Statistics](statistics.md). The older **inKey** and **Results** pages became Clean,
and **inCrate** became Discover; a link to any of them opens the page that
replaced it. There is no **Tools** group any more: when CuePoint has no page to
reopen, it opens on the Library. Double-clicking a track there plays it; the bar
along the bottom of the window is the player, which appears when you first play or queue
a track and stays until you quit — see [Playing music](player.md).

Collapse the sidebar with the arrow button under the logo (**Collapse sidebar
(Ctrl+B)**), or press **Ctrl+B**, or choose **View > Sidebar**. Collapsed, it shows
the logo and icons only; hover any icon to see its name and hint, and screen readers
still announce the full label.

## Searching

Press **Ctrl+K** (**Cmd+K** on a Mac) from anywhere, or click **Search** in the sidebar
(an icon alone when the sidebar is collapsed), and a search window opens with the
cursor in its field. Type at least two characters; one letter shows "Keep typing: at
least 2 letters". Search looks at track titles, artists, albums and labels. The field
starts empty each time.

The results are a list you can use from the keyboard: **Up** and **Down** move
through them, **Enter** (or a click) opens the Library on that track, selected, with
its details in Track details, and **Shift+Enter** plays it. Each row also has a
small play button. **Enter** or a click closes the window and opens the track. **Esc**
closes it without doing anything, and puts you back where you were.

If you have not imported a Rekordbox file yet, search says so rather than
reporting that nothing matched — those are different problems. Import one from
the [Library](library.md) page. If CuePoint is still starting, search says "Search
will work once CuePoint has finished starting." If a search fails, it says "Search
didn't work. Try again."

**Ctrl+K searches your whole library. Ctrl+F searches the table in front of
you.** They are deliberately different keys, because they do different things.

## The Camelot wheel

The key chip in Track details, or the wheel button in the player bar, opens a wheel (from the player bar it opens just above the bar, lined up with its button; from Track details, beside the key) of the 24 keys, drawn as two rings of
wedges: the minor keys (A) in the inner ring and the major keys (B) in the outer one,
12 at the top like a clock. It lights the key of the track you have selected, or, with
nothing selected, the track that is playing, and the keys that mix with it: one step
either way round the wheel in the same ring, and the relative key in the other ring. A
line under the wheel names the track and its key, for example "Selected: Strobe · 8A" or
"Playing: Strobe · 8A".

The key is the track's Beatport key (see [Library](library.md)); Rekordbox's key is
not used. So the wheel says what is missing:

- With no track selected or playing it lights nothing and says "Select or play a
  track to light its key."
- A selected track with no Beatport key lights nothing and says "This track has no
  Beatport key yet", with **Match on Beatport**, which opens Clean. It does this even
  while a track with a key plays: the track you selected wins.

**Click a key** to open the whole Library on every track in that key, in any
notation: the click replaces the search, the filters, the quick-filter chips and the
playlist or Collection you had open, with one filter, "Key is 9A". Each key's tooltip
says so ("9A: show every 9A track in the Library"). The Library's **Key** list can then
add the other keys that were lit.

The button is in Track details, so it needs a selected track; with none selected, play
one and use the player bar's key below. From the keyboard, **Tab** to the wheel button
and press **Enter**; inside, the
**Left** and **Right** arrows move round the ring, **Up** and **Down** switch rings,
and **Enter** filters. **Esc**, a click outside or the button again closes it. Each
key is a button named for what it is, for example "8A, A minor, compatible".

The key in the [player bar](player.md#the-player-bar)'s track line opens the same
wheel for the playing track, whatever is selected, captioned "Playing: …", even when Track
details has nothing to show.

## The menu bar

CuePoint has one menu bar, its own, in place of the generic one Electron adds and
the small Help menu CuePoint used to draw inside the window.

- **CuePoint** (on a Mac only): **About CuePoint**, **Settings** (**Cmd+,**) and
  **Quit**.
- **File**: **Import a Rekordbox file...** (**Ctrl+O**) opens the Library and asks for a
  Rekordbox XML file (the same as **Change file…** in Settings →
  Rekordbox); **Check for
  changes** (**Ctrl+R** or **F5**) starts the same check; **Match ticked
  playlists** (**Ctrl+M**; **⌘⇧M** on a Mac, because **⌘M** minimizes the window) presses
  Clean's **Match ticked playlists** while the playlists list is shown; **Sync to
  files…** (**Ctrl+Shift+S**) does what the step bar's **Sync and Reload Tag** step does
  while a playlist's review is shown with ticked tracks. From another page each key opens
  Clean; elsewhere in Clean they do nothing; **Export to
  Rekordbox…** (**Ctrl+E**) opens the Library's export from any page.
- **Edit**: **Undo**, **Redo**, **Cut**, **Copy**, **Paste** and **Select all**, so
  copying and pasting work in every text field, including the pasted Beatport token.
- **View**: **Size** (Extra small, Small, Medium, Large and Extra large, with the one in use
  ticked; every size can be chosen), **Larger text** (**Ctrl+=**), **Smaller text** (**Ctrl+-**), **Default text size**
  (**Ctrl+0**), **Track details** (**Ctrl+I**), **Sidebar** (**Ctrl+B**), **Search library…**
  (**Ctrl+K**) and **Activity** (**Ctrl+Shift+A**). These keys change the Size setting, the
  same one as Settings → Appearance; they never zoom the page. **Settings** (**Ctrl+,**) is
  in **File** on Windows and Linux.
- **Go**: **Library** (**Ctrl+1**), **Clean** (**Ctrl+2**), **Keys** (**Ctrl+3**),
  **Statistics** (**Ctrl+4**), **Prepare** (**Ctrl+5**) and **Discover** (**Ctrl+6**), in the
  sidebar's order. On a Mac, Cmd takes the place of Ctrl. Settings keeps **Ctrl+,**.
- **Help**: **Getting started** (opens the Get started panel), **Words CuePoint uses**, **Keyboard shortcuts** (**Ctrl+/**), **Get help**, **How to get
  your Rekordbox file**, **Privacy** (opens Settings → Privacy), and on Windows
  and Linux **About CuePoint**. **Get help** holds the note, the help file and, under
  **Details for support**, **Diagnostics** and **Log viewer**. A menu item ends in "…"
  only when what it opens asks you for something first, as **Search library…** does.

A development build of CuePoint adds a **Developer** menu with reload and the
developer tools (and **Diagnostics** and **Log viewer**); a released build has none.

## Track details

The panel on the right shows details for whatever track you have selected. It opens
when you select a track and folds away when nothing is selected. Drag its left
edge, which lights up when the pointer is on it, to resize it, or use the arrow keys once the edge has focus. Close it with
the **×** button, the **Details** button or **Ctrl+I**, and open it with the **Details**
button or **Ctrl+I** even with nothing selected; the page then keeps your choice until you
change it, and other pages are not affected. **Details** is the last button in every page's
header, after a small divider, and looks pressed while the panel is open. Folded, the page
uses the whole width.
Discover's search page never opens it by itself, and its Artist, Label and Similar
tracks pages share one open or closed choice with it.

While the [queue](player.md#the-queue) is open it takes the whole right-hand column;
**Ctrl+I** (or **View → Track details**) then closes the queue and Track details
comes back folded, unless a track is selected, in which case it opens.

If you sized it on a large monitor and later open CuePoint on a smaller screen,
it shrinks to fit rather than pushing the page off-screen — and returns to your
chosen width when there is room again.

On the Library and Clean pages it shows everything CuePoint knows about the
selected track: its artwork, buttons to play it, your own values, what Rekordbox
sent, its Beatport match, and its history. They sit under four tabs (Overview,
Beatport, Where and Yours), and the panel remembers the tab you last chose. See [Track details](library.md#track-details).

## The status strip

The strip along the bottom is empty when all is well, and shows text only while CuePoint
is starting, when work is running, or when something stops. While
it starts it says **Starting up…**, or **Getting ready…** the first time you open
CuePoint, before you have been through the guide. If CuePoint's background process
stops, the banner above the page says so and the strip stays quiet rather than repeat
it (see below). The version number is in **Help > About CuePoint** and in Settings → About & updates.

If the background process stops, CuePoint starts it again for you. After three
failed attempts it stops trying and the banner above the page says so, rather than
retrying forever and hiding a real fault. Every start is listed in Activity, so a process that keeps stopping is
visible rather than silently patched over.

### When CuePoint stops in the background

One banner appears above the page, not above the sidebar: **CuePoint stopped working
in the background. Nothing was changed.** Beside it is **Start it
again**, and **Library loaded at 5:17 PM** is the time CuePoint last heard from its background process, so you know how old what you see on the page is. While it
starts again the banner says **CuePoint stopped working in the background. Starting
it again (1 of 3)…** If that does not work it says **CuePoint could not start in the
background. Quit and open CuePoint again.** and offers **Get help**.

While the banner is up the page is dimmed and its buttons and links do nothing,
so nothing fails one click at a time. Clicking one points you to the banner. You can
still read the page, scroll, select text, use the sidebar and search, and open
Help. The banner and the dimming go away by themselves as soon as CuePoint is
running again.

When nothing is running the strip shows nothing more. While something is running
in the background — matching a playlist, for example — the strip names it and shows
its progress from wherever you are in the app, including work that was already
running before the window was reloaded. Each count is written the same way:
**Matching on Beatport · 120 of 4,000**. Hover over the name, or tab to it, for
what CuePoint is doing and whether you can keep working.

At the right end the strip says whether you are signed in to Beatport. While you are
not, **Beatport · not signed in** is followed by a **Sign in to Beatport** button that
opens the sign-in window from any page (it is greyed while that window is open, and
says so if the window could not open). Matching and Discover need the sign-in; once
you are signed in the button goes away. With a token set in your computer's
environment, or no sign-in window available, the button opens **Settings** on the
token field instead.

When more than one thing is running, **+2 more** opens a small list of all of it,
each with its progress and a **Stop** button where the work can be stopped. Press
**Esc** or click elsewhere to close it.

The waveform analysis shows as **Analyzing waveforms · 1,234 of 50,000**, counting
your whole library; hover over it for the rate and the time left. Its button is
**Pause** rather than Stop, because that is what it does: the analysis stays
paused, after a restart too, until you resume it from Settings → Waveforms. It also steps aside on its own for an import, a refresh, a
file check or a tag write, and carries on after them. See
[Waveforms](waveforms.md).

## Activity

Click **Activity** in the status strip, choose **View → Activity**, or press **Ctrl+Shift+A**, for a list of
what CuePoint has done, newest first and grouped by day (**Today**, **Yesterday**,
then dates such as **Oct 3**): backups, app starts, imports and refreshes, file
checks, matches, edits to many tracks at once, and tags written to files. Each
entry has a short word for its kind and the counts and names that matter; the
rest of what was recorded is behind its **Details**. Times read like the rest of the app ("4:58 PM"), and names are in curly quotes.
A day's app starts are one entry, such as **Started 3 times**. An entry's words are a link
to the page that holds what it recorded: a match opens Clean, an edit the Library, a dig
Discover.

Some entries can be acted on where they are listed. A change to many tracks
offers **Undo all of these**, and a save to files offers **Undo**; each asks once
more before it does anything. See
[Undoing a change](library.md#undoing-a-change) and
[Undoing a sync](library.md#undoing-a-sync).

An interrupted Beatport match is listed here too, with **Resume**: resuming
matches only the tracks it had not reached. See [Clean](clean.md#match).

## Keyboard shortcuts

To see the shortcuts, press **Ctrl+/** (or **F1**), or choose **Help > Keyboard shortcuts**. The dialog lists them by context (Pages, Everywhere, Library, Keys, Prepare, Tables, Clean, Check the match, Player). Type in its **Search** field to filter the list by context, action or key. It is a reference: it does not rebind keys, and every key it lists does something. [Accessibility](accessibility.md) has the same list and says how CuePoint works with a screen reader, high contrast and reduced motion. On a Mac the list shows the Mac keys (⌘) itself.

| Shortcut | Does |
| --- | --- |
| **Ctrl+1** to **Ctrl+6** | Go to Library, Clean, Keys, Statistics, Prepare or Discover (**Go** menu) |
| **Ctrl+O** | Import a Rekordbox file |
| **Ctrl+,** | Open Settings |
| **Ctrl+R** / **F5** | Check for changes |
| **Ctrl+M** | Presses Clean's **Match ticked playlists** while the playlists list is shown; from another page it opens Clean; elsewhere in Clean it does nothing. On a Mac it is **⌘⇧M**, because **⌘M** minimizes the window |
| **Ctrl+Shift+S** | Sync to files…: does what the step bar's **Sync and Reload Tag** step does while a playlist's review is shown with ticked tracks; from another page it opens Clean; elsewhere in Clean it does nothing |
| **Ctrl+E** | Export to Rekordbox… |
| **Ctrl+=** / **Ctrl+-** / **Ctrl+0** | Larger text, smaller text, the default text size |
| **Ctrl+K** | Search your library (**View → Search library…**) |
| **Ctrl+F** | Search within the table on screen |
| **Ctrl+A** | Select every track matching what you are looking at |
| **Enter** | On the Library table: play the selected track |
| **Shift+F10** | On the Library table: open the track menu |
| **F2** / **Delete** | In the Collections list: rename or delete the selected Collection |
| **Alt+Up** / **Alt+Down** | On the Library table, in a Collection: move the selected track up or down |
| **Up** / **Down** | In any track table: select the previous or next track |
| **Shift+Up** / **Shift+Down** | Add the next track up or down to the selection |
| **Home** / **End**, **Page Up** / **Page Down** | Jump to the first or last track, or a page at a time |
| **Ctrl+Space** | Add or remove the focused track (on a Mac, **Cmd+click** does this; Cmd+Space is Spotlight) |
| **Esc** | Let go of a selection, or close what is open |
| **Ctrl+B** | Collapse or expand the sidebar |
| **Ctrl+I** | Show or hide Track details; while the queue is open, close it and bring Track details back |
| **Ctrl+Shift+A** | Open Activity (**View → Activity**) |
| **F6** / **Shift+F6** | Go to the next or previous pane: the sidebar, the page and its panes, Track details or the queue, the player |
| **Ctrl+Up** / **Ctrl+Down** | In a track table: move without selecting |
| **Space** | Play or pause, on every page |
| **Alt+T** | Go to the newest message, to reach its **Undo** before it goes |
| **Ctrl+/** or **F1** | All keyboard shortcuts |

Lists follow two patterns. In the playlist tree, **Enter** opens the playlist. In a track
table, **Enter** plays the track, **Space** plays or pauses as everywhere, and **Ctrl+Space**
ticks a track or adds it to the selection.

Clean's Match area keeps its own keys, listed below, in the review table and its side panel.

On Prepare, **Left** / **Right** resize the source panel once its divider has focus,
and **Enter** saves a track's mix-in or mix-out time.

In Clean's Match area, in the review table and its side panel:

| Shortcut | Does |
| --- | --- |
| **Up** / **Down** | Previous or next track |
| **Home** / **End** | First or last track |
| **Ctrl+A** | Select every track |
| **Esc** | Close the side panel |
| **Enter** | Play the track |
| **Ctrl+Space** | Tick or untick the track (**Space** plays or pauses, as everywhere) |
| **N** | Next track still to check |

In the **Check the match** side panel, with focus in the panel but not on one of its buttons:

| Shortcut | Does |
| --- | --- |
| **Left** / **Right** | Pick the previous or next candidate |
| **1**–**9** | Pick a candidate by its number |
| **Enter** | Use the picked match and go to the next track |
| **Shift+Enter** | Use the picked match and stay on the track |
| **Backspace** | Leave the track out |

In the player's queue, with a queued track focused:

| Shortcut | Does |
| --- | --- |
| **Up** / **Down** | Select the previous or next queued track |
| **Home** / **End** | First or last queued track |
| **Enter** | Play the queued track |
| **Menu key** / **Shift+F10** | Open the menu for the queued track |
| **Alt+Up** / **Alt+Down** | Move the queued track |
| **Delete** | Remove the queued track |

These keys do nothing while you are typing in a field or have a dialog open.

The player's keys (**Space**, **Ctrl** with the arrow keys, and the media keys) are in [Playing music](player.md#from-the-keyboard).

Every part of the window can be reached with **Tab** alone, in the order it
appears on screen: search, sidebar, page, Track details, status strip. Dialogs
take focus when they open, keep **Tab** inside themselves, close on **Escape**,
and hand focus back to whatever opened them.

## Messages

Short messages (a save, a reset) appear in the bottom-right corner above the player and status strip. Ones that only tell you something went well or give you information go by themselves after a few seconds, longer if they offer a button such as **Undo**. Errors and warnings stay until you close them with the **×** (**Close message**). Hovering over a message, or moving keyboard focus into it, keeps it on screen until you move away. **Alt+T** moves focus to the newest message's button, so its **Undo** is a key away; **Ctrl+Z** presses it.

## Settings

**Settings** is one page in sections, with a list of links at the top (in a rail
on the left when the window is wide) that scroll to each: **Appearance**,
**Motion**, **Playback**, **Waveforms**, **Beatport**, **Rekordbox**,
**Privacy** and **About & updates**. A setting that applies the moment you change
it shows a small **Saved** beside it for a couple of seconds. Every section reads
the same way: a status line first (what stands now, with a small status icon),
then its settings. While anything in a section differs from its default, a quiet
**Reset to defaults** shows at the right of the section's title; it acts at once,
and the message that follows ("Motion reset") offers **Undo**. Rekordbox and
About & updates hold no settings, so they have no reset. A field is as wide as it
needs to be, with its name above it. The link for the section you are reading is
marked by its text and a bar at its edge, and the link you chose stays marked
until you scroll, even for the last sections that cannot reach the top of the
page. **About & updates** shows the version and has **Check for updates** and
**What's new**, then **Get help**, **Keyboard shortcuts**, **About CuePoint** and
**Getting started** (the Get started panel again), the same as the Help menu;
when updates cannot be checked, the reason is written above the buttons.

## Motion

**Settings → Motion** is one choice: **Follow system**, **On**, **Off** or
**Custom**. **Follow system** (the default) turns every kind of movement on
unless your system asks for less; its label says what the system asks now
("Follow system (now: reduced)"). **On** turns every kind on whatever the system
asks, and **Off** turns every kind off. **Custom** is chosen for you when the
kinds differ, and choosing it yourself changes nothing until you change a kind.
**Custom** shows the list: a switch for each of ten kinds of movement, in three
groups. **When you act**: **Button presses**, **Things you
drag and drop** and **Hover and keyboard focus**. **When things change**:
**Changing state**, **Opening and closing panels and dialogs**, **Changing
page**, **Moving between views** and **Alerts and confirmations**. **While you
wait or scroll**: **Loading** and **Scrolling**. Each switch has a line saying
what moves, and a small square beside it that moves once when you turn the
switch on. **Reset to defaults** (which acts at once, and offers **Undo**) goes
back to **Follow system** with them all on.

Below the choice, **Dancing crowd** (on by default) shows the crowd button on
the player bar, which opens the [Party view](player.md#the-party-view). Turning
it off hides the button and closes the view. **Reset to defaults** turns it back on.

The first line says whether your system is set to reduce animations. While it
is and **Follow system** is chosen, nothing moves, and motion works again as soon
as you turn the system setting off or choose **On**. **Custom** keeps whichever
of the two you chose last. Turning a kind off never hides anything: you still see the same
words and states, just without the movement.

What opens, closes or changes the page (pages, dialogs, menus, filter lists,
toasts, Track details and the tab underline) moves smoothly and settles quickly.
Small decorations (the spinner, a refused value's shake, chart bars, the wheel's
lit keys, badges and counts that change) move in whole-pixel steps. No fade is
ever stepped. Here is where each kind shows:

- **Button presses**: a button darkens and sits down a notch the moment you press
  it, and so do checkboxes and radio buttons; the star rating sits down a notch.
  The **Saved** tick steps up into place.
- **Things you drag and drop**: a row you pick up dims and shifts aside, a row
  you drop settles into its place, the queue's drop marker steps in, and a
  column's resize handle shows a line while you hover or drag it.
- **Hover and keyboard focus**: a row in a track table shows a bar on its edge
  under the pointer, and a control steps into its focus ring. Nothing else moves
  under the pointer.
- **Changing state**: a badge that changes kind or words steps once, the tab you
  pick is lit at once while its underline grows out from the middle, and a section
  of Track details slides open when you open it.
  The Camelot wheel's lit keys step as they light, and on the Keys page a key's
  count steps when it changes, on the wheel and in the list.
- **Opening and closing panels and dialogs**: dialogs (search included), menus,
  the Library's filter lists, the **+N more** list, hint tips, toasts, the Track
  details panel and the Camelot wheel ease in and fade out quickly. A closing dialog
  or menu takes no clicks while it fades: whatever is behind it takes them at once.
- **Changing page**: the new page eases in once it has been drawn; the sidebar,
  player and status strip stay still. It never waits for the page's data.
- **Moving between views**: a search result glides into its row in the Library
  when you open it. That is the only one: a table row you pick does not move, so a
  double-click to play and a shift-click range always land.
- **Alerts and confirmations**: a time Prepare refuses, a chapter length it
  refuses, shakes; new dig results and a finished background task pulse once.
- **Loading**: a small pixel spinner turns while the library is being read, and
  rows of a table that have not arrived yet pulse. Rows hold still while you scroll.
- **Scrolling**: in Settings, a section's heading settles as it comes into view (the link
  for the section you are reading is highlighted, and never moves). Track tables never animate as they
  scroll.

## Size and theme

**Settings → Appearance** has three choices, all remembered. **Theme** is
**Neo dark**, **Retro 16-bit**, **Classic**, **Club neon** or **Muted**, or a
custom theme you made. **Create custom theme…** opens the editor on the page,
under your custom themes: nine colors, each with a swatch that opens the color
picker and a hex code you can type (such as `#7c5cff`), and the borders are made
from them. The editor opens on the colors you are using now and changes nothing
in the app until you change a color, which then previews live, undimmed;
**Cancel** puts everything back. The custom theme in use says **In use** where
the others have **Apply**, and each has a **⋯** menu with **Edit…** and
**Delete…** (which asks first). **Size of text and
controls** is **Extra small (1×)**, **Small (1.25×)**, **Medium (1.5×)** (the default),
**Large (2×)** or **Extra large (3×)**. Table rows follow the size, so
the text in them is never cut. Every size can be chosen on every screen. A size
that would leave fewer than four rows in the Library on your screen still works, and
Settings says so under the choice ("Large and Extra large show fewer rows on this
screen."). The size that suits your screen is marked "suggested for this
screen". A new install opens at Small on a screen shorter than 860 pixels and
at Medium otherwise (at Extra small if Small would be too big too). If you chose a size
before, or you updated from an earlier version, CuePoint keeps it, and opens at
Medium if you never chose one.

**Plain font** (off by default) changes the face of buttons, tabs, chips, column headers, table
controls and the sidebar from the pixel face to Inter, the face the tables already use. Page
titles, dialog titles and the CuePoint name in the sidebar stay pixel. It applies at once, and
before the window first draws the next time you start CuePoint.

**Tables** holds more choices. **Row density** is **Compact** (the default) or
**Roomy**: rows are as tall as the text size times the density, so a Compact
Library shows many more tracks than before. **Color key chips** (on) draws each key
as a chip in its Camelot color; off, keys are plain text. **Keys written as** is
**Camelot (8A)** (the default), **Musical (Am)** or **Both (8A · Am)**: it changes how a key is
written everywhere it is shown (tables, the wheel, the player bar, Prepare and Statistics) and
nothing else, so files and exports keep their own notation and a chip keeps its Camelot color.

**Reset to defaults** sets Neo dark at the default size, the pixel font, Compact rows, colored keys and Camelot keys at once, and the
message that follows has **Undo**. Your custom themes are kept.

## Privacy and error reports

**Settings → Privacy** has a switch, **Send error reports**, on by default in released builds.
When CuePoint hits an unexpected error, it sends one report to Sentry (EU region) so the bug can be
fixed. A report says what went wrong, where in CuePoint's code, the steps that led to it, the
version and your operating system. It never carries your file, folder, track, artist, label or
playlist names, your notes, tags or Beatport sign-in. Turn the switch off and nothing more is sent, at once,
with no restart. **Help → Privacy** opens Settings → Privacy, where the switch is; the full
list, and how long Sentry keeps a report, is in the [Privacy Notice](../policy/privacy-notice.md).
The CLI never sends error reports.

Under **When CuePoint quits**, **Clear cache** and **Clear logs** clear them each
time CuePoint closes. This is the one place those choices are made: the **Privacy
details** dialog explains them and links here.
