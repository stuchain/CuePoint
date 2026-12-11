/**
 * The panel's width in pixels: 320 at 1x times the text size, held to half the window as Track
 * details' own width is (`inspectorWidthPx`), so a large text size does not push the page off the
 * screen. Unlike Track details it does not give way to the table's room: a guide that is too
 * narrow to read is no help, and it can be hidden.
 */
import { useEffect, useState } from "react";

import { useScaleFactor } from "../../tokens/ScaleContext";
import { inspectorWidthPx } from "../shell/inspectorState";

/** The panel's width at 1x, from the mockups. */
export const GUIDE_WIDTH = 320;

export function useGuideWidth(): number {
  const scale = useScaleFactor();
  const [windowWidth, setWindowWidth] = useState(() => (typeof window === "undefined" ? 1280 : window.innerWidth));

  useEffect(() => {
    const measure = () => setWindowWidth(window.innerWidth);
    measure();
    window.addEventListener("resize", measure);
    return () => window.removeEventListener("resize", measure);
  }, []);

  return inspectorWidthPx(GUIDE_WIDTH, scale, windowWidth);
}
