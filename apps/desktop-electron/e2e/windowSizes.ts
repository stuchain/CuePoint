import { expect, type ElectronApplication, type Page } from "@playwright/test";

/**
 * The window a person on Windows really has. It is 1,280 × 800 outside; the frame and the
 * menu bar take 16 px of width and 65 px of height, so the page inside is 1,264 × 735. Linux
 * under xvfb has no such frame, so a spec that measures layout measures both: the window as
 * it opens, then this inner size.
 */
export const WINDOWS_INNER = { width: 1264, height: 735 } as const;

/** Whether the window's display is scaled by a fraction (Windows at 125% or 150%). */
async function fractionalDisplay(app: ElectronApplication): Promise<boolean> {
  return app.evaluate(({ BrowserWindow, screen }) => {
    const win = BrowserWindow.getAllWindows()[0];
    const factor = win ? screen.getDisplayMatching(win.getBounds()).scaleFactor : 1;
    return !Number.isInteger(factor);
  });
}

/**
 * Sets the page's inner size (not the window's outer one) and waits for the page to be that size.
 *
 * On a display scaled by a fraction Windows' own frame rounds, and the page comes out a few pixels
 * short of what was asked for. The size asked for is then moved half the difference at a time: asking
 * for one pixel more can give several, so the whole difference would step over the right size and
 * back. What is left may be one pixel, since not every size is a whole number of device pixels.
 */
export async function setInnerSize(
  app: ElectronApplication,
  page: Page,
  size: { width: number; height: number } = WINDOWS_INNER,
): Promise<void> {
  const within = (await fractionalDisplay(app)) ? 1 : 0;
  const ask = { ...size };
  for (let attempt = 0; attempt < (within ? 10 : 1); attempt += 1) {
    await app.evaluate(({ BrowserWindow }, { width, height }) => {
      BrowserWindow.getAllWindows()[0]?.setContentSize(width, height);
    }, ask);
    if (!within) break;
    // Nothing says a resize has finished; the corrected size is asked for once this one has settled.
    await page.waitForTimeout(300);
    const got = await page.evaluate(() => ({ width: window.innerWidth, height: window.innerHeight }));
    const off = { width: size.width - got.width, height: size.height - got.height };
    if (Math.abs(off.width) <= within && Math.abs(off.height) <= within) break;
    const step = (short: number) => Math.sign(short) * Math.ceil(Math.abs(short) / 2);
    ask.width += step(off.width);
    ask.height += step(off.height);
  }
  await expect
    .poll(
      () =>
        page.evaluate(
          ([width, height, slack]) =>
            Math.abs(window.innerWidth - width) <= slack && Math.abs(window.innerHeight - height) <= slack
              ? "as asked"
              : `${window.innerWidth} × ${window.innerHeight}`,
          [size.width, size.height, within] as const,
        ),
      { message: `the page is ${size.width} × ${size.height} inside` },
    )
    .toBe("as asked");
  // Layout settles on the frame after the resize.
  await page.evaluate(() => new Promise<void>((done) => requestAnimationFrame(() => requestAnimationFrame(() => done()))));
}

/** The window's outer size is this one: exactly, or within 2 px where a scaled display rounds it. */
export async function expectOuterSize(app: ElectronApplication, width: number, height: number): Promise<void> {
  const within = (await fractionalDisplay(app)) ? 2 : 0;
  const size = await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0]?.getSize());
  expect(size, "there is a window").toBeDefined();
  const [w, h] = size!;
  const near = Math.abs(w! - width) <= within && Math.abs(h! - height) <= within;
  expect(near ? [width, height] : size, "the window's outer size").toEqual([width, height]);
}
