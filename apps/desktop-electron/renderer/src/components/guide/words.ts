/**
 * The words CuePoint uses: one list for the guide's word cards and Help › Words CuePoint uses.
 *
 * Each definition is the glossary's own (docs/user-guide/glossary.md, Terms), word for word:
 * words.test.ts fails when one drifts. Change the glossary entry and this together. `step` is the guide step whose card shows
 * the word (1 to 6), or null for a word only the Help dialog lists.
 */
export interface GuideWord {
  term: string;
  def: string;
  step: number | null;
}

export const GUIDE_WORDS: readonly GuideWord[] = [
  {
    term: "Rekordbox file",
    def: "The list of your tracks and playlists that Rekordbox writes out (rekordbox.xml). CuePoint reads it; it never changes Rekordbox.",
    step: 1,
  },
  {
    term: "Beatport sign-in",
    def: "Your Beatport account, so CuePoint can look tracks up and Discover can find new music. CuePoint asks Beatport's own page for it and never sees your password.",
    step: 2,
  },
  {
    term: "Match",
    def: "CuePoint looks each track up on Beatport and brings back its key, genre, label and year.",
    step: 3,
  },
  {
    term: "To check",
    def: "A match CuePoint is not sure about. It waits for you to use it or leave it out.",
    step: 4,
  },
  {
    term: "Confirmed",
    def: "A match you agreed with, or one CuePoint was sure about. Its values are ready to sync.",
    step: 4,
  },
  {
    term: "Sync",
    def: "Writes the values you confirmed into your music files. It is the only time CuePoint changes a file, and Undo puts the files back.",
    step: 5,
  },
  {
    term: "Reload Tag",
    def: "Rekordbox's own command that reads a track's file again. Needed after every Sync.",
    step: 6,
  },
  {
    term: "Key",
    def: "A track's musical key, written in the notation chosen in Settings (Camelot, \"8A\", by default; or Musical, \"Am\", or Both) with its name (\"A minor\") in Track details. It is the key you typed, or else the key of the track's confirmed Beatport match, or else the key in your file (Rekordbox's own). A checked key (Beatport's, or yours) has a small tick after it; a key from your file has a question mark until a Beatport match replaces it. A track with none shows \"—\". Only checked keys are written to files and exports.",
    step: null,
  },
  {
    term: "Set",
    def: "A running order prepared on the Prepare page: tracks in the order you will play them, in chapters, with planned times. It sits in the Collections tree beside Collections, and a track may be in it more than once.",
    step: null,
  },
  {
    term: "Collection",
    def: "Your own list of tracks in CuePoint. Not Rekordbox's Collection, which is every track.",
    step: null,
  },
  {
    term: "Dig",
    def: "A search on Discover for new Beatport music, built from the artists and labels already in your library.",
    step: null,
  },
  {
    term: "Wantlist",
    def: "The Beatport tracks you want, kept on Discover with a note, until you have them.",
    step: null,
  },
];

/** The cards of one guide step: usually one word, two on step 4. */
export function wordsForStep(step: number): GuideWord[] {
  return GUIDE_WORDS.filter((word) => word.step === step);
}
