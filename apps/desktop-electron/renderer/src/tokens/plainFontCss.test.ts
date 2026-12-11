/**
 * The Plain font in the stylesheets (R1): `data-font="plain"` turns controls and labels into Inter,
 * while page titles, dialog titles and the logo name keep the pixel face through `--font-title`,
 * which nothing overrides. The test reads the sources as text.
 */
import { describe, expect, it } from "vitest";

import tokens from "./tokens.css?raw";
import indexCss from "../index.css?raw";
import screenHeader from "../components/shell/ScreenHeader.css?raw";
import modal from "../components/Modal.css?raw";
import html from "../../index.html?raw";
import main from "../main.tsx?raw";

/** The declarations of every rule whose selector list contains `selector` exactly, joined. */
function ruleBody(css: string, selector: string): string {
  const bare = css.replace(/\/\*[\s\S]*?\*\//g, "");
  const bodies: string[] = [];
  for (const [, selectors, body] of bare.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    if (selectors!.split(",").some((part) => part.trim() === selector)) bodies.push(body!);
  }
  if (bodies.length === 0) throw new Error(`no rule ${selector}`);
  return bodies.join("\n");
}

describe("the Plain font stylesheet rules", () => {
  it("points the control and voice faces at the data face under data-font=plain", () => {
    const body = ruleBody(tokens, ':root[data-font="plain"]');
    expect(body).toMatch(/--font-control:\s*var\(--font-data\)/);
    expect(body).toMatch(/--font-voice:\s*var\(--font-data\)/);
  });

  it("defines --font-title as the pixel face, and never overrides it", () => {
    expect(ruleBody(tokens, ":root")).toMatch(/--font-title:\s*var\(--font-pixel-digits\)/);
    expect(ruleBody(tokens, ':root[data-font="plain"]')).not.toMatch(/--font-title/);
    expect(tokens.match(/--font-title:/g)).toHaveLength(1);
  });

  it("sets page and dialog titles, and the brand name, in --font-title", () => {
    expect(ruleBody(indexCss, ".cp-text-page")).toMatch(/font-family:\s*var\(--font-title\)/);
    expect(ruleBody(indexCss, ".cp-text-dialog")).toMatch(/font-family:\s*var\(--font-title\)/);
    expect(ruleBody(screenHeader, ".cp-screen-header__title")).toMatch(/font-family:\s*var\(--font-title\)/);
    expect(ruleBody(modal, ".cp-modal__title")).toMatch(/font-family:\s*var\(--font-title\)/);
    const brand = ruleBody(tokens, ':root[data-font="plain"] .cp-sidebar__brand-name');
    expect(brand).toMatch(/font-family:\s*var\(--font-title\)/);
  });

  it("puts the figures beside controls in Inter too, where the pixel digits are set directly", () => {
    for (const selector of [".cp-sidebar__count", ".cp-tabs__detail", ".cp-queue__count", ".keys-tracks__count", ".cp-digits"]) {
      const body = ruleBody(tokens, `:root[data-font="plain"] ${selector}`);
      expect(body, selector).toMatch(/font-family:\s*var\(--font-data\)/);
    }
  });
});

describe("the Plain font before the first paint", () => {
  it("has a boot script in index.html, before the module script, reading the stored key", () => {
    const script = /<script id="boot-font">([\s\S]*?)<\/script>/.exec(html)?.[1] ?? "";
    expect(script).toContain('"cuepoint-plain-font"');
    expect(html.indexOf('id="boot-font"')).toBeLessThan(html.indexOf('type="module"'));
    document.documentElement.removeAttribute("data-font");
    localStorage.setItem("cuepoint-plain-font", "true");
    new Function(script)();
    expect(document.documentElement.dataset.font).toBe("plain");
    localStorage.clear();
    document.documentElement.removeAttribute("data-font");
    new Function(script)();
    expect(document.documentElement.dataset.font).toBeUndefined();
  });

  it("is applied from main.tsx, before the reporting wait", () => {
    expect(main).toMatch(/applyPlainFont\(\)/);
    expect(main.indexOf("applyPlainFont()")).toBeLessThan(main.indexOf("await Promise.race"));
  });
});
