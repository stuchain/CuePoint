import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { GuideSidebarEntry } from "./GuideSidebarEntry";
import { closeGuide, finishGuide, resetGuideForTests, useGuideOpen } from "./guideState";

// The entry reads what the guide ticks from; a fixed three of six keeps these tests about the entry.
vi.mock("./useGuideProgress", () => ({ useGuideProgress: () => ({ doneCount: 3 }) }));

function Open() {
  return <span data-testid="open">{String(useGuideOpen())}</span>;
}

function renderEntry(collapsed = false) {
  return render(
    <>
      <GuideSidebarEntry collapsed={collapsed} />
      <Open />
    </>,
  );
}

beforeEach(() => {
  localStorage.clear();
  resetGuideForTests();
});

afterEach(() => {
  localStorage.clear();
  resetGuideForTests();
});

describe("the sidebar's Get started entry", () => {
  it("says how far along the guide is, with a bar", () => {
    renderEntry();
    const entry = screen.getByRole("button", { name: "Get started, 3 of 6 done" });
    expect(entry).toHaveTextContent("3/6");
    expect(entry.querySelector(".cp-guide-entry__fill")).toHaveStyle({ width: "50%" });
  });

  it("opens the guide when pressed, and is a button, not a toggle", async () => {
    renderEntry();
    act(() => closeGuide());
    expect(screen.getByTestId("open")).toHaveTextContent("false");
    const entry = screen.getByRole("button", { name: /^Get started/ });
    expect(entry).not.toHaveAttribute("aria-pressed");
    await userEvent.click(entry);
    expect(screen.getByTestId("open")).toHaveTextContent("true");
  });

  it("is not there for someone who finished the old tour", () => {
    localStorage.setItem("cuepoint-onboarding-complete", "1");
    resetGuideForTests();
    renderEntry();
    expect(screen.queryByRole("button", { name: /^Get started/ })).toBeNull();
  });

  it("is gone for good once the guide is finished", () => {
    renderEntry();
    act(() => finishGuide());
    expect(screen.queryByRole("button", { name: /^Get started/ })).toBeNull();
  });

  it("keeps its name in the collapsed rail, where only the icon shows", () => {
    renderEntry(true);
    expect(screen.getByRole("button", { name: "Get started, 3 of 6 done" })).toBeInTheDocument();
    expect(screen.queryByText("3/6")).toBeNull();
  });

  it("wears the accent's frame, as the mockup draws it", () => {
    const css = Object.values(
      import.meta.glob<string>("./GuideSidebarEntry.css", { query: "?raw", import: "default", eager: true }),
    ).join("\n");
    expect(css).toMatch(/\.cp-guide-entry\s*\{[^}]*border-color:\s*var\(--accent-primary\)/);
  });
});
