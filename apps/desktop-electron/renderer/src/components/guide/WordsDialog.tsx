/**
 * Help › Words CuePoint uses: every word the guide's cards explain, and a few more, in one list.
 * The list is `words.ts`, the same one the guide's word cards are cut from.
 */
import { Modal } from "../Modal";
import { GUIDE_WORDS } from "./words";
import "./WordsDialog.css";

interface WordsDialogProps {
  open: boolean;
  onClose: () => void;
}

export function WordsDialog({ open, onClose }: WordsDialogProps) {
  return (
    <Modal open={open} title="Words CuePoint uses" size="medium" onClose={onClose}>
      <dl className="words-dialog">
        {GUIDE_WORDS.map((word) => (
          <div key={word.term} className="words-dialog__entry">
            <dt className="words-dialog__term">{word.term}</dt>
            <dd className="words-dialog__def">{word.def}</dd>
          </div>
        ))}
      </dl>
    </Modal>
  );
}
