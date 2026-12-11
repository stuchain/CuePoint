/**
 * Every size is allowed (R3): the two biggest, Large (2×) and Extra large (3×), in a
 * 1,280 × 800 window. Each page's header holds all it has (nothing reaches past the header's bottom
 * edge, as headerFits.spec.ts checks at the app's smallest width), no page scrolls sideways, and
 * every field still shows as a box (fieldsVisible.spec.ts). The page may show fewer rows; it must not break.
 */
import { test, expect } from "@playwright/test";
import { DESTINATIONS, importCollection, launch, makeWorkspace, openDestination, ready, setLook, settle, writeExport } from "./a11yHarness";

const ws = makeWorkspace();
test.afterAll(() => ws.cleanup());

test("headers fit and fields show at Large and Extra large in 1280 x 800", async () => {
  test.setTimeout(600_000);
  const app = await launch(ws);
  const failures: string[] = [];
  try {
    const window = await ready(app);
    await importCollection(window, writeExport(ws.workspace));
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0]?.setSize(1280, 800));
    expect(await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0]?.getSize())).toEqual([1280, 800]);
    for (const scale of [2, 3]) {
      await setLook(window, { scale });
      for (const destination of DESTINATIONS) {
        await openDestination(window, destination);
        await settle(window);
        const found = await window.evaluate(() => {
          const out: string[] = [];
          const header = [...document.querySelectorAll<HTMLElement>("main.app-main .cp-screen-header")].find((el) => el.offsetParent);
          if (header) {
            const bottom = header.getBoundingClientRect().bottom;
            const deepest = Math.max(...[...header.querySelectorAll("*")].map((el) => el.getBoundingClientRect().bottom));
            if (deepest - bottom > 0) out.push(`header content ${Math.round(deepest - bottom)}px past its bottom edge`);
          }
          const main = document.querySelector<HTMLElement>("main.app-main");
          if (main && main.scrollWidth > main.clientWidth + 1) out.push(`scrolls sideways by ${main.scrollWidth - main.clientWidth}px`);
          const clear = (colour: string) => colour === "transparent" || /rgba\([^)]*,\s*0\)$/.test(colour);
          const ground = (from: Element): string => {
            for (let el = from.parentElement; el; el = el.parentElement) {
              const bg = getComputedStyle(el).backgroundColor;
              if (!clear(bg)) return bg;
            }
            return getComputedStyle(document.body).backgroundColor;
          };
          const fields = document.querySelectorAll("main.app-main .cp-select__control, main.app-main .cp-search-field__input, main.app-main .cp-textfield__input");
          for (const field of fields) {
            const box = field.getBoundingClientRect();
            if (!(field as HTMLElement).offsetParent || box.width < 10 || box.height < 10) continue;
            const style = getComputedStyle(field);
            if (!clear(style.borderTopColor) && style.borderTopWidth !== "0px") continue;
            if (style.backgroundColor === ground(field)) out.push(`field "${field.getAttribute("aria-label") ?? field.className}" has no visible box`);
          }
          return out;
        });
        for (const problem of found) failures.push(`${scale}× ${destination.link}: ${problem}`);
      }
    }
  } finally {
    await app.close();
  }
  expect(failures).toEqual([]);
});
