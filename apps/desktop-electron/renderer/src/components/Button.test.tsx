/**
 * Component-level tests for Button.
 *
 * This is the first rendering test in the renderer: until now the suite covered
 * only pure utility modules, so no component's behaviour was verified anywhere
 * — `.test.tsx` files were not even collected. It doubles as the template for
 * testing the components the Library and Player phases will add.
 *
 * These assert behaviour a user would notice (a disabled button not firing its
 * handler, a loading button hiding its label) rather than markup details, so
 * they survive restyling.
 */
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { Button } from "./Button";
import css from "./Button.css?raw";
import tokensCss from "../tokens/tokens.css?raw";
import { parseRules, stripComments } from "../test/cssRules";

describe("Button", () => {
  it("renders its label", () => {
    render(<Button>Import Library</Button>);
    expect(
      screen.getByRole("button", { name: "Import Library" }),
    ).toBeInTheDocument();
  });

  it("calls onClick when pressed", async () => {
    const onClick = vi.fn();
    render(<Button onClick={onClick}>Run</Button>);

    await userEvent.click(screen.getByRole("button", { name: "Run" }));

    expect(onClick).toHaveBeenCalledTimes(1);
  });

  it("does not call onClick when disabled", async () => {
    const onClick = vi.fn();
    render(
      <Button disabled onClick={onClick}>
        Run
      </Button>,
    );

    await userEvent.click(screen.getByRole("button", { name: "Run" }));

    expect(onClick).not.toHaveBeenCalled();
  });

  it("keeps keyboard focus while loading, and still ignores clicks (A6)", async () => {
    const onClick = vi.fn();
    const { rerender } = render(<Button onClick={onClick}>Match</Button>);
    const button = screen.getByRole("button");
    button.focus();
    rerender(
      <Button loading onClick={onClick}>
        Match
      </Button>,
    );
    expect(document.activeElement).toBe(button);
    expect(button).toHaveAttribute("aria-disabled", "true");
    await userEvent.click(button);
    await userEvent.keyboard("{Enter}");
    expect(onClick).not.toHaveBeenCalled();
  });

  it("keeps focus while soft-disabled, and ignores clicks (A6)", async () => {
    const onClick = vi.fn();
    render(
      <Button softDisabled onClick={onClick}>
        Follow
      </Button>,
    );
    const button = screen.getByRole("button");
    expect(button).not.toBeDisabled();
    expect(button).toHaveAttribute("aria-disabled", "true");
    await userEvent.click(button);
    expect(onClick).not.toHaveBeenCalled();
  });

  it("is aria-disabled while loading, so a job cannot be started twice", async () => {
    const onClick = vi.fn();
    render(
      <Button loading onClick={onClick}>
        Match
      </Button>,
    );

    const button = screen.getByRole("button");
    expect(button).toHaveAttribute("aria-disabled", "true");

    await userEvent.click(button);
    expect(onClick).not.toHaveBeenCalled();
  });

  it("keeps its label while loading, with a spinner before it and aria-busy (C13)", () => {
    render(<Button loading>Match</Button>);
    const button = screen.getByRole("button", { name: /Match/ });
    expect(button).toHaveAttribute("aria-busy", "true");
    expect(button).toHaveTextContent("Match");
    expect(button.textContent).not.toBe("…");
    const spinner = button.querySelector(".cp-spinner");
    expect(spinner).not.toBeNull();
    expect(spinner!.compareDocumentPosition(button.querySelector(".cp-btn__label")!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  // M346: the spinner is laid over the content, which stays in the layout, so the button keeps its size.
  it("keeps its icon and label in the markup while loading, the spinner beside them to be overlaid", () => {
    const { container } = render(
      <Button loading icon="search">
        Match
      </Button>,
    );
    expect(container.querySelector(".cp-btn__spinner")).not.toBeNull();
    expect(container.querySelector(".cp-btn__icon")).not.toBeNull();
    expect(container.querySelector(".cp-btn__label")).toHaveTextContent("Match");
  });

  it("is not busy when it is not loading", () => {
    render(<Button>Match</Button>);
    expect(screen.getByRole("button")).not.toHaveAttribute("aria-busy");
  });

  it("puts an icon after its words with iconEnd", () => {
    render(<Button iconEnd="chevron-right">Next</Button>);
    const button = screen.getByRole("button", { name: "Next" });
    const label = button.querySelector(".cp-btn__label")!;
    const icon = button.querySelector('svg[data-icon="chevron-right"]')!;
    expect(label.compareDocumentPosition(icon) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("defaults to type=button so it cannot submit a form", () => {
    render(<Button>Safe</Button>);
    expect(screen.getByRole("button")).toHaveAttribute("type", "button");
  });

  it("is the grey secondary button unless a variant is named (C5)", () => {
    render(<Button>Plain</Button>);
    expect(screen.getByRole("button")).toHaveClass("cp-btn--secondary");
    expect(screen.getByRole("button")).not.toHaveClass("cp-btn--primary");
  });

  it("applies the variant class", () => {
    render(<Button variant="danger">Delete</Button>);
    expect(screen.getByRole("button")).toHaveClass("cp-btn--danger");
  });

  it("renders an icon alongside the label", () => {
    render(<Button icon={<span data-testid="icon">*</span>}>Play</Button>);

    expect(screen.getByTestId("icon")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Play/ })).toBeInTheDocument();
  });

  it("keeps caller-supplied class names", () => {
    render(<Button className="extra">Go</Button>);
    expect(screen.getByRole("button")).toHaveClass("extra");
  });

  it("draws a disabled button by colour, with no opacity (T6)", () => {
    const rules = parseRules(stripComments(css)).filter((r) => /:disabled|aria-disabled/.test(r.selector));
    expect(rules.length).toBeGreaterThan(0);
    for (const rule of rules) {
      expect(rule.body).not.toMatch(/opacity/);
    }
    const body = rules.map((r) => r.body).join("\n");
    // P38: transparent with the faint line; the primary is the one mix (disabledLook.test.ts).
    expect(body).toMatch(/background:\s*transparent/);
    expect(body).toMatch(/border-color:\s*var\(--border-disabled\)/);
    expect(body).toMatch(/color:\s*var\(--fg-disabled\)/);
    expect(body).toMatch(/cursor:\s*default/);
  });

  it("gives aria-disabled the same look as disabled and no hover or press (C2)", () => {
    const rules = parseRules(stripComments(css));
    const look = rules.find((r) => /aria-disabled="true"\]:not\(\.cp-btn--loading\)/.test(r.selector) && /color:\s*var\(--fg-disabled\)/.test(r.body));
    expect(look, "a rule greys [aria-disabled=true]").toBeDefined();
    const hover = rules.find((r) => /:hover/.test(r.selector) && /linear-gradient/.test(r.body))!;
    expect(hover.selector).toMatch(/:not\(\[aria-disabled="true"\]\)/);
    const press = rules.find((r) => /:active/.test(r.selector))!;
    expect(press.selector).toMatch(/:not\(\[aria-disabled="true"\]\)/);
  });

  it("draws an on toggle (aria-pressed) as the selected fill and a 1px accent line in the control weight (D1, P2)", () => {
    const rule = parseRules(stripComments(css)).find((r) => /\[aria-pressed="true"\]/.test(r.selector) && /\.cp-btn/.test(r.selector))!;
    expect(rule.body).toMatch(/background:\s*var\(--bg-selected\)/);
    expect(rule.body).toMatch(/border-color:\s*var\(--accent-primary\)/);
    expect(rule.body).toMatch(/color:\s*var\(--fg-primary\)/);
    // P2: the pressed weight is the control weight (medium), so nothing jumps.
    expect(rule.body).toMatch(/font-weight:\s*var\(--control-font-weight\)/);
  });

  it("is at least two control heights wide, except the small button (C7, C120)", () => {
    expect(css).toMatch(/\.cp-btn\s*\{[^}]*min-width:\s*calc\(var\(--control-height\) \* 2\)/);
    expect(css).toMatch(/\.cp-btn--sm\s*\{[^}]*min-width:\s*0/);
  });

  it("fills primary with --accent-fill and the danger confirm with --danger-fill (R2-8)", () => {
    expect(css).toMatch(/\.cp-btn--primary\s*\{[^}]*background:\s*var\(--accent-fill\)[^}]*color:\s*var\(--fg-on-accent\)/);
    expect(css).toMatch(/\.cp-btn--danger-confirm\s*\{[^}]*background:\s*var\(--danger-fill\)[^}]*color:\s*var\(--fg-primary\)/);
  });

  it("draws danger as a red outline, write as a green fill and quiet as words only", () => {
    expect(css).toMatch(/\.cp-btn--danger\s*\{[^}]*background:\s*transparent[^}]*color:\s*var\(--danger-text\)/);
    expect(css).toMatch(/\.cp-btn--write\s*\{[^}]*background:\s*var\(--accent-write\)[^}]*color:\s*var\(--fg-on-status\)/);
    expect(css).toMatch(/\.cp-btn--quiet\s*\{[^}]*background:\s*transparent/);
  });

  it.each([
    ["write", "cp-btn--write"],
    ["danger-confirm", "cp-btn--danger-confirm"],
    ["quiet", "cp-btn--quiet"],
    ["standard", "cp-btn--secondary"],
  ] as const)("the %s variant draws %s", (variant, cls) => {
    render(<Button variant={variant}>Go</Button>);
    expect(screen.getByRole("button")).toHaveClass("cp-btn", cls);
  });

  it("is small with size=sm (T12)", () => {
    render(<Button size="sm">Go</Button>);
    expect(screen.getByRole("button")).toHaveClass("cp-btn--sm");
    expect(css).toMatch(/--control-height-sm:[^;]*0\.8/);
  });

  it("is only its icon with iconOnly, named by its aria-label (T10)", () => {
    render(<Button iconOnly icon="close" aria-label="Close" />);
    const button = screen.getByRole("button", { name: "Close" });
    expect(button).toHaveClass("cp-btn--icon");
    expect(button.querySelector('svg[data-icon="close"]')).not.toBeNull();
    expect(button.querySelector(".cp-btn__label")).toBeNull();
  });

  it("requires an aria-label on an icon-only button, in its types (T10)", () => {
    // @ts-expect-error an icon-only button with no name does not compile
    const nameless = <Button iconOnly icon="close" />;
    expect(nameless).toBeTruthy();
  });

  it("draws an icon-only glyph at the small icon size (T10)", () => {
    expect(css).toMatch(/\.cp-btn--icon \.cp-pixel-icon\s*\{[^}]*width:\s*var\(--icon-size-sm\)[^}]*height:\s*var\(--icon-size-sm\)/);
  });

  it("greys only a disabled button that is not loading, and marks a loading icon button busy", () => {
    expect(css).toMatch(/\.cp-btn:disabled:not\(\.cp-btn--loading\)\s*[,{]/);
    render(<Button iconOnly icon="close" aria-label="Close" loading />);
    expect(screen.getByRole("button", { name: "Close" })).toHaveAttribute("aria-busy", "true");
  });

  it("shares one small height between sm and icon-only sm", () => {
    expect(css).toMatch(/--control-height-sm:/);
    expect(css).not.toMatch(/\.cp-btn--sm\s*\{[^}]*calc\(var\(--control-height\) \* 0\.8\)/);
  });
});

describe("the quiet secondary button in bars, rows and cards (P3)", () => {
  const rules = parseRules(stripComments(css)).filter(
    (r) => r.selector.includes(".cp-toolbar") && r.selector.includes(".cp-btn--secondary") && !r.selector.includes(".cp-btn__icon"),
  );
  // The Q1 hang rules (margins on the first and last quiet button) share the list; they are pinned below.
  const hangs = rules.filter((r) => /margin-inline-(start|end)/.test(r.body));
  const rest = rules.filter((r) => !/:hover|:is\(:disabled/.test(r.selector) && !hangs.includes(r));
  const hover = rules.filter((r) => /:hover/.test(r.selector));

  // M342 (D30 A): the one rule is now two. A bar's button rests on the faint --bar-btn-rest fill;
  // a small button in a table or a card still rests bare. Both drop the frame.
  it("strips the frame in the bars (resting on the faint bar fill) and, for small buttons, in tables and cards", () => {
    const tokens = parseRules(stripComments(tokensCss)).find((r) => r.selector === ":root")!.body;
    expect(tokens).toMatch(/--bar-btn-rest:\s*color-mix\(in srgb, var\(--fg-primary\) 4%, transparent\)/);
    expect(rest).toHaveLength(1);
    const selector = rest[0]!.selector;
    for (const container of [".cp-toolbar", ".cp-filter-bar", ".cp-selection-bar", ".cp-track-actions", ".prepare-row-buttons"]) {
      expect(selector, container).toContain(container);
    }
    expect(rest[0]!.body).toMatch(/background:\s*var\(--bar-btn-rest\)/);
    expect(rest[0]!.body).toMatch(/border-color:\s*transparent/);
    const rows = parseRules(stripComments(css)).find((r) =>
      /^:where\(\.track-table, \.cp-data-table, \.cp-card\)\s+\.cp-btn--secondary\.cp-btn--sm:not/.test(r.selector) &&
      !/:hover|:is\(:disabled|cp-btn__icon/.test(r.selector),
    )!;
    expect(rows.body).toMatch(/background:\s*transparent/);
    expect(rows.body).toMatch(/border-color:\s*transparent/);
  });

  it("keeps the on look on a button whose menu is open, in every quiet rule (M341)", () => {
    for (const rule of parseRules(stripComments(css))) {
      if (!rule.selector.includes(".cp-btn--secondary:not(.cp-btn--framed)") || /margin-inline/.test(rule.body)) continue;
      for (const part of rule.selector.split(/,\s*(?=:where|\.cp-btn--quiet)/)) {
        if (!part.includes(".cp-btn--secondary")) continue;
        expect(part, part).toContain(':not([aria-pressed="true"]):not([aria-expanded="true"])');
      }
    }
  });

  it("leaves a framed button and a toggle that is on alone", () => {
    expect(rest[0]!.selector).toContain(":not(.cp-btn--framed)");
    expect(rest[0]!.selector).toContain(':not([aria-pressed="true"])');
  });

  it("brings the fill and frame back on hover, never while disabled", () => {
    expect(hover).toHaveLength(1);
    expect(hover[0]!.selector).toContain(":hover:not(:disabled)");
    expect(hover[0]!.body).toMatch(/background:\s*var\(--hover-fill\)/);
    expect(hover[0]!.body).toMatch(/border-color:\s*var\(--border-control\)/);
  });
});

describe("a quiet button's words sit on the edge (Q1, L2)", () => {
  const hangs = parseRules(stripComments(css)).filter(
    (r) => r.selector.includes(".cp-toolbar") && /margin-inline-(start|end)/.test(r.body),
  );

  it("pulls the first quiet button out at the start and the last at the end, by its padding and border", () => {
    const start = hangs.find((r) => /margin-inline-start/.test(r.body))!;
    const end = hangs.find((r) => /margin-inline-end/.test(r.body))!;
    expect(start.selector).toMatch(/:first-child/);
    expect(end.selector).toMatch(/:last-child/);
    for (const rule of [start, end]) {
      expect(rule.body).toContain("calc(-1 * (var(--space-sm) + var(--control-border-width)))");
      // Never a framed button or a toggle that is on: their box is drawn, so the box sits on the edge.
      expect(rule.selector).toContain(":not(.cp-btn--framed)");
      expect(rule.selector).toContain(':not([aria-pressed="true"])');
      // A Hint wrapper is looked through.
      expect(rule.selector).toContain(".cp-hint:");
    }
  });
});

// P35, P36: an icon in a quiet control is muted and takes the text colour on hover; a menu chevron is
// the small muted mark four pixels (at 1x) after the word.
describe("icon colour in quiet controls (P35, P36)", () => {
  const rules = parseRules(stripComments(css));

  it("mutes the icon of a quiet button and brightens it on hover, never while disabled", () => {
    const muted = rules.find((r) => r.selector.includes(".cp-btn__icon") && !r.selector.includes(":hover"));
    const hover = rules.find((r) => r.selector.includes(".cp-btn__icon") && r.selector.includes(":hover"));
    expect(muted?.body).toMatch(/color:\s*var\(--fg-muted\)/);
    expect(muted?.selector).toContain(":not(:disabled)");
    expect(hover?.body).toMatch(/color:\s*var\(--fg-primary\)/);
    expect(hover?.selector).toContain(":hover:not(:disabled)");
  });

  it("draws the menu chevron muted, --space-xs after the word", () => {
    const menu = rules.find((r) => r.selector.trim() === ".cp-btn__menu");
    expect(menu?.body).toMatch(/margin-inline-start:\s*var\(--space-xs\)/);
    expect(menu?.body).toMatch(/color:\s*var\(--fg-muted\)/);
  });
});

