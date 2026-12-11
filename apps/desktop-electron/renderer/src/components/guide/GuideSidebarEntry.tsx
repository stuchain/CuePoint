/**
 * "Get started N/6" in the sidebar, above Settings, while the guide is not finished: a small bar
 * under the words, and a click opens the guide. Gone for good once the guide is done, and for
 * anyone who had finished the old tour.
 */
import { Hint } from "../Hint";
import { PixelIcon } from "../PixelIcon";
import { GUIDE_STEP_IDS } from "./guideSteps";
import { openGuide, useGuideEntryShown, useGuideOpen } from "./guideState";
import { useGuideProgress } from "./useGuideProgress";
import "./GuideSidebarEntry.css";

export function GuideSidebarEntry({ collapsed }: { collapsed: boolean }) {
  const shown = useGuideEntryShown();
  return shown ? <Entry collapsed={collapsed} /> : null;
}

function Entry({ collapsed }: { collapsed: boolean }) {
  const { doneCount } = useGuideProgress();
  const open = useGuideOpen();
  const total = GUIDE_STEP_IDS.length;
  return (
    <Hint text={collapsed ? `Get started: ${doneCount}/${total}` : undefined} portal placement="right">
      <button
        type="button"
        className="cp-sidebar__link cp-guide-entry"
        aria-label={`Get started, ${doneCount} of ${total} done`}
        aria-pressed={open}
        onClick={openGuide}
      >
        <span className="cp-sidebar__icon" aria-hidden>
          <PixelIcon name="panel-right" />
        </span>
        {!collapsed && (
          <>
            <span className="cp-sidebar__label">Get started</span>
            <span className="cp-sidebar__count" aria-hidden>
              {doneCount}/{total}
            </span>
            <span className="cp-guide-entry__bar" aria-hidden>
              <span className="cp-guide-entry__fill" style={{ width: `${(doneCount / total) * 100}%` }} />
            </span>
          </>
        )}
      </button>
    </Hint>
  );
}
