import { useCallback, useEffect, type ReactNode } from "react";
import { closeGuide, useGuideOpen } from "../guide/guideState";
import { QueuePanel } from "../player/QueuePanel";
import { closeQueue, useQueueOpen } from "../player/queuePanelState";
import { publishDetails, showDetailsSoon } from "./detailsToggle";
import { useShellCommand } from "./shellCommands";
import { isDialogOpen } from "./shellKeyboard";

interface RightColumnProps {
  /** Track details, which has the column whenever neither the queue nor the guide is open. */
  children: ReactNode;
  /** The Get started panel, shown in Track details' place while the guide is open. */
  guide?: ReactNode;
}

/**
 * The queue while it is open; the Get started guide while that is open; the Track details panel
 * otherwise (R2-1, DEC-264).
 *
 * The queue is a place to work in, so it takes the whole column rather than
 * sharing it, and it sits beside the table instead of above the player bar,
 * where it used to take the table's height away. Track details comes back when
 * the queue closes.
 *
 * Track details is unmounted while the queue or the guide is open, and with it the View ›
 * Track details command and Ctrl+I that it answers. Asking for Track details
 * is exactly what these two mean then, so they close the queue, or the guide. The queue wins
 * over the guide, which is still there when the queue closes.
 */
export function RightColumn({ children, guide }: RightColumnProps) {
  const queueOpen = useQueueOpen();
  const guideOpen = useGuideOpen();
  if (queueOpen) return <QueueDock />;
  if (guideOpen && guide) return <GuideDock>{guide}</GuideDock>;
  return <>{children}</>;
}

/** The guide in the column, with the same two ways back to Track details as the queue's. */
function GuideDock({ children }: { children: ReactNode }) {
  // Asking for Track details is asking to see it, so it is opened, not only uncovered.
  useWayBack(closeGuide, showDetailsSoon);
  return <>{children}</>;
}

/** The queue in the column, and the two ways back to Track details. */
function QueueDock() {
  useWayBack(closeQueue);
  return <QueuePanel onClose={closeQueue} />;
}

/** What asking for Track details means while another panel has the column: close that panel. */
function useWayBack(back: () => void, then?: () => void) {
  const close = useCallback(() => {
    back();
    then?.();
  }, [back, then]);
  useShellCommand("toggle-inspector", close);
  // The header's Details toggle asks for Track details, which is what closing the queue gives.
  useEffect(() => {
    publishDetails({ open: false, toggle: close });
    return () => publishDetails(null);
  }, [close]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && !event.shiftKey && event.key.toLowerCase() === "i") {
        if (isDialogOpen()) return;
        event.preventDefault();
        close();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [close]);
}
