/**
 * Show me: a spotlight that dims the page and outlines the real control, with a small tip.
 *
 * It opens the page first, then finds the control and focuses it. It does not trap focus and lets
 * the pointer through to the control, Escape or Got it ends it, and nothing in it moves, so it has
 * nothing to hold back for reduced motion. A control that is not on screen gets the tip alone,
 * saying where to go, rather than a failure.
 */
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useLocation, useNavigate } from "react-router-dom";

import { useLayerStack } from "../../hooks/useLayerStack";
import { Button } from "../Button";
import { SHOW_ME, endShowMe, useShowMe } from "./spotlightTargets";
import { GUIDE_STEP_IDS } from "./guideSteps";
import "./GuideSpotlight.css";

/** How long to look for the control after opening its page: the page draws a moment after the route. */
const SEARCH_MS = 1500;
/** On the page already, the control is there or it is not. */
const SEARCH_HERE_MS = 300;
const SEARCH_EVERY_MS = 50;

interface Box {
  top: number;
  left: number;
  width: number;
  height: number;
}

function boxOf(element: HTMLElement): Box {
  const rect = element.getBoundingClientRect();
  return { top: rect.top, left: rect.left, width: rect.width, height: rect.height };
}

export function GuideSpotlight() {
  const asked = useShowMe();
  return asked ? <Spotlight key={asked.step} step={asked.step} state={asked.state} /> : null;
}

/** Whether a press of the keyboard can reach the element as it is. */
function focusable(element: HTMLElement): boolean {
  return element.tabIndex >= 0;
}

function Spotlight({ step, state }: { step: (typeof GUIDE_STEP_IDS)[number]; state?: Record<string, unknown> }) {
  const target = SHOW_ME[step]!;
  const navigate = useNavigate();
  const location = useLocation();
  const [box, setBox] = useState<Box | null>(null);
  const [searching, setSearching] = useState(true);
  const [foundTip, setFoundTip] = useState<{ title: string; text: string } | null>(null);
  const element = useRef<HTMLElement | null>(null);
  const tip = useRef<HTMLDivElement>(null);
  const isTop = useLayerStack(true);
  const start = useRef(location.pathname);

  // The page first.
  // With a state to carry (a playlist's review) the page is opened even when it is the one shown.
  const opening = Boolean(target.path) && (start.current !== target.path || state !== undefined);
  useEffect(() => {
    if (opening && target.path) navigate(target.path, state ? { state } : undefined);
    // The request is one thing: it is made once, when the spotlight opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Leaving the page it opened ends it: the control it points at is no longer there to point at.
  useEffect(() => {
    if (location.pathname !== start.current && location.pathname !== target.path) endShowMe();
  }, [location.pathname, target.path]);

  // Then the control, looked for until the page has drawn it.
  useEffect(() => {
    let stopped = false;
    const began = Date.now();
    const look = () => {
      if (stopped) return;
      const found = target.find();
      if (found) {
        element.current = found;
        setFoundTip(target.tipFor?.(found) ?? null);
        found.scrollIntoView?.({ block: "nearest", inline: "nearest" });
        setBox(boxOf(found));
        setSearching(false);
        // Focus goes to the control, where a keyboard user can press it; nothing is trapped. Words
        // that are not a control (the status strip's) are made reachable while the tip is up.
        if (!focusable(found)) {
          found.tabIndex = -1;
          loaned = found;
        }
        if (typeof found.focus === "function") found.focus({ preventScroll: true });
        // Pressing the control is doing what the tip showed: the tip has done its work.
        found.addEventListener("click", endShowMe, { once: true });
        pressed = found;
        return;
      }
      if (Date.now() - began >= (opening ? SEARCH_MS : SEARCH_HERE_MS)) {
        setSearching(false);
        return;
      }
      timer = window.setTimeout(look, SEARCH_EVERY_MS);
    };
    let loaned: HTMLElement | null = null;
    let pressed: HTMLElement | null = null;
    let timer = window.setTimeout(look, 0);
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      loaned?.removeAttribute("tabindex");
      pressed?.removeEventListener("click", endShowMe);
    };
  }, [target, opening]);

  // The outline follows the control when the window or a scroller moves it.
  const follow = useCallback(() => {
    const found = element.current;
    if (found?.isConnected) setBox(boxOf(found));
  }, []);
  useEffect(() => {
    if (!box) return;
    window.addEventListener("resize", follow);
    window.addEventListener("scroll", follow, true);
    return () => {
      window.removeEventListener("resize", follow);
      window.removeEventListener("scroll", follow, true);
    };
    // `box` only switches the listeners on once there is something to follow.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [box !== null, follow]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || !isTop()) return;
      event.preventDefault();
      event.stopPropagation();
      endShowMe();
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [isTop]);

  // The tip sits under the control, or above it when the window has no room below.
  const [placed, setPlaced] = useState<{ top: number; left: number } | null>(null);
  useLayoutEffect(() => {
    const card = tip.current;
    if (!card || !box) {
      setPlaced(null);
      return;
    }
    const gap = 8;
    const { width, height } = card.getBoundingClientRect();
    const below = box.top + box.height + gap;
    const top = below + height <= window.innerHeight ? below : Math.max(gap, box.top - gap - height);
    const left = Math.min(Math.max(gap, box.left), Math.max(gap, window.innerWidth - width - gap));
    setPlaced({ top, left });
  }, [box]);

  const number = GUIDE_STEP_IDS.indexOf(step) + 1;
  const missing = !searching && !box;

  return createPortal(
    <div className="cp-spotlight" data-missing={missing ? "" : undefined}>
      {box ? (
        <span
          className="cp-spotlight__outline"
          aria-hidden="true"
          style={{ top: box.top, left: box.left, width: box.width, height: box.height }}
        />
      ) : null}
      {!searching ? (
        <div
          ref={tip}
          className="cp-spotlight__tip"
          role="group"
          aria-label="Show me"
          style={placed ? { top: placed.top, left: placed.left } : undefined}
          data-placed={placed ? "" : undefined}
        >
          {missing ? (
            <p className="cp-spotlight__text">{target.missing}</p>
          ) : (
            <>
              <p className="cp-spotlight__title">{(foundTip ?? target.tip).title}</p>
              <p className="cp-spotlight__text">{(foundTip ?? target.tip).text}</p>
              <p className="cp-spotlight__step">Step {number} of {GUIDE_STEP_IDS.length}</p>
            </>
          )}
          <div className="cp-spotlight__actions">
            <Button variant="primary" size="sm" onClick={endShowMe} autoFocus={missing}>
              Got it
            </Button>
          </div>
        </div>
      ) : null}
    </div>,
    document.body,
  );
}
