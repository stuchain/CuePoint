/**
 * Stars and a heart under the artist and label in Track details (E4, K4): the quickest way to rate
 * or favorite the track shown. Click a star to rate; click the current rating again to clear it.
 * It writes as the Yours tab's rating does (`useTrackMetadata`): on screen at once, put back with
 * the engine's reason when it refuses.
 */
import { useId } from "react";

import type { TrackMetadata } from "../../api/cuepointBridge.types";
import { Button } from "../../components/Button";
import { Hint } from "../../components/Hint";
import { nextRating, RATING_STARS, starLabel } from "./trackEdits";
import { useTrackMetadata } from "./useTrackMetadata";
import "./TrackRateFavorite.css";

interface TrackRateFavoriteProps {
  trackId: number;
  metadata: TrackMetadata;
  onError: (message: string) => void;
  onSaved?: () => void;
}

const STARS = Array.from({ length: RATING_STARS }, (_, index) => index + 1);

export function TrackRateFavorite({ trackId, metadata, onError, onSaved }: TrackRateFavoriteProps) {
  const editor = useTrackMetadata({ trackId, metadata, onError, onSaved });
  const record = editor.metadata;
  const lit = record.effective_rating ?? 0;
  const labelId = useId();

  const pick = (star: number) => {
    const wanted = nextRating(record.rating, star);
    if (wanted === null) editor.clearRating();
    else editor.setRating(wanted);
  };

  return (
    <div className="cp-track-rate">
      <span id={labelId} className="cp-visually-hidden">
        Rate
      </span>
      <div className="cp-track-rate__stars" role="group" aria-labelledby={labelId}>
        {STARS.map((star) => (
          <Button
            key={star}
            variant="quiet"
            size="sm"
            iconOnly
            icon={star <= lit ? "star" : "star-outline"}
            aria-label={starLabel(star)}
            aria-pressed={lit === star}
            className={star <= lit ? "cp-track-rate__star cp-track-rate__star--on" : "cp-track-rate__star"}
            onClick={() => pick(star)}
          />
        ))}
      </div>
      <Hint text={record.favorite ? "Remove from favorites" : "Add to favorites"}>
        <Button
          variant="secondary"
          size="sm"
          iconOnly
          icon={record.favorite ? "heart" : "heart-outline"}
          aria-label={record.favorite ? "Remove from favorites" : "Favorite"}
          onClick={() => editor.setFavorite(!record.favorite)}
        />
      </Hint>
    </div>
  );
}
