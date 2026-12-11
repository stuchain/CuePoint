import { ToastProvider } from "../Toast";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useEffect } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { PlayerSnapshot, QueueWindow } from "../../api/cuepointBridge.types";
import { EMPTY_AUDIO_STATE } from "../player/playerFormat";
import { resetPlayerStore } from "../player/playerStore";
import { resetQueuePanelStateForTests, setQueueOpen, useQueueOpen } from "../player/queuePanelState";
import { closeGuide, openGuide, resetGuideForTests, useGuideOpen } from "../guide/guideState";
import { DetailsToggle, publishDetails } from "./detailsToggle";
import { RightColumn } from "./RightColumn";
import { emitShellCommand } from "./shellCommands";

/**
 * The right column (R2-1, DEC-264).
 *
 * Track details has the column until the queue is opened, then the queue takes
 * all of it. Both ways back are held here: the queue's own Close button, and
 * the two ways of asking for Track details (View › Track details, Ctrl+I),
 * which nothing else answers while the Inspector is unmounted.
 */

const snapshot: PlayerSnapshot = {
  status: { available: true, running: true, reconnecting: false, restartAttempts: 0 },
  playback: {
    filePath: null,
    playing: false,
    paused: true,
    positionSeconds: null,
    durationSeconds: null,
    volume: 100,
    muted: false,
  },
  queue: { length: 0, currentId: null, currentIndex: -1, currentItem: null, shuffle: false, repeat: "off" },
  audio: EMPTY_AUDIO_STATE,
};

function installBridge(): void {
  window.cuepoint = {
    player: {
      getState: vi.fn().mockResolvedValue(snapshot),
      subscribeState: vi.fn((onState: (state: PlayerSnapshot) => void) => {
        onState(snapshot);
        return vi.fn();
      }),
      queueWindow: vi.fn(async (offset: number): Promise<QueueWindow> => ({ offset, total: 0, items: [] })),
    },
  } as unknown as typeof window.cuepoint;
}

/** Reads the store from outside the column, so a test can see what a command did to it. */
function OpenProbe() {
  return <span data-testid="open">{String(useQueueOpen())}</span>;
}

function GuideProbe() {
  return <span data-testid="guide-open">{String(useGuideOpen())}</span>;
}

function renderColumn() {
  return render(
    <ToastProvider>
      <RightColumn guide={<div>Guide stub</div>}>
        <div>Track details stub</div>
      </RightColumn>
      <OpenProbe />
      <GuideProbe />
    </ToastProvider>,
  );
}

beforeEach(() => {
  // An old user's profile: the guide does not open by itself (the tests open it when they want it).
  localStorage.setItem("cuepoint-onboarding-complete", "1");
  resetGuideForTests();
  resetPlayerStore();
  installBridge();
});

afterEach(() => {
  localStorage.clear();
  resetGuideForTests();
  resetQueuePanelStateForTests();
  resetPlayerStore();
  vi.restoreAllMocks();
  delete (window as { cuepoint?: unknown }).cuepoint;
});

const queue = () => screen.queryByRole("complementary", { name: "Playback queue" });
const stub = () => screen.queryByText("Track details stub");

describe("what the column holds", () => {
  it("shows Track details while the queue is closed", () => {
    renderColumn();

    expect(stub()).toBeInTheDocument();
    expect(queue()).toBeNull();
  });

  it("gives the whole column to the queue while it is open", async () => {
    renderColumn();

    act(() => setQueueOpen(true));

    expect(await screen.findByRole("complementary", { name: "Playback queue" })).toBeInTheDocument();
    expect(stub()).toBeNull();
  });

  it("brings Track details back when the queue is closed from its panel", async () => {
    renderColumn();
    act(() => setQueueOpen(true));

    fireEvent.click(await screen.findByRole("button", { name: "Close the queue" }));

    await waitFor(() => expect(queue()).toBeNull());
    expect(stub()).toBeInTheDocument();
  });
});

describe("asking for Track details while the queue is open", () => {
  it("View > Track details closes the queue", async () => {
    renderColumn();
    act(() => setQueueOpen(true));
    await screen.findByRole("complementary", { name: "Playback queue" });

    act(() => emitShellCommand("toggle-inspector"));

    expect(screen.getByTestId("open")).toHaveTextContent("false");
    expect(stub()).toBeInTheDocument();
  });

  it.each([
    ["Ctrl+I", { key: "i", ctrlKey: true }],
    ["Cmd+I", { key: "I", metaKey: true }],
  ])("%s closes the queue", async (_name, init) => {
    renderColumn();
    act(() => setQueueOpen(true));
    await screen.findByRole("complementary", { name: "Playback queue" });

    fireEvent.keyDown(window, init);

    expect(screen.getByTestId("open")).toHaveTextContent("false");
    expect(stub()).toBeInTheDocument();
  });

  it("leaves Ctrl+Shift+I alone", async () => {
    renderColumn();
    act(() => setQueueOpen(true));
    await screen.findByRole("complementary", { name: "Playback queue" });

    fireEvent.keyDown(window, { key: "i", ctrlKey: true, shiftKey: true });

    expect(screen.getByTestId("open")).toHaveTextContent("true");
  });

  it("keeps focus where the user is typing", async () => {
    render(
      <ToastProvider>
        <input aria-label="Search" />
        <RightColumn>
          <div>Track details stub</div>
        </RightColumn>
      </ToastProvider>,
    );
    act(() => setQueueOpen(true));
    await screen.findByRole("complementary", { name: "Playback queue" });
    const input = screen.getByLabelText("Search");
    input.focus();

    fireEvent.keyDown(input, { key: "i", ctrlKey: true });

    expect(queue()).toBeNull();
    expect(document.activeElement).toBe(input);
  });

  it("does nothing to the queue while it is closed", () => {
    renderColumn();

    act(() => emitShellCommand("toggle-inspector"));
    fireEvent.keyDown(window, { key: "i", ctrlKey: true });

    expect(screen.getByTestId("open")).toHaveTextContent("false");
    expect(stub()).toBeInTheDocument();
  });

  it("does not swallow Ctrl+I while closed, so Track details still hears it", () => {
    renderColumn();

    const allowed = fireEvent.keyDown(window, { key: "i", ctrlKey: true });

    expect(allowed).toBe(true);
  });
});

describe("the Get started guide in the column", () => {
  const guide = () => screen.queryByText("Guide stub");

  // Closing the guide by asking for Track details leaves a beat's wait for it to mount; let it end
  // inside its own test, with nothing published, so it cannot reach into the next one.
  afterEach(async () => {
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 5));
    });
  });

  it("takes Track details' place while it is open, and gives it back when hidden", () => {
    renderColumn();
    expect(stub()).toBeInTheDocument();
    expect(guide()).toBeNull();

    act(() => openGuide());
    expect(guide()).toBeInTheDocument();
    expect(stub()).toBeNull();

    act(() => closeGuide());
    expect(guide()).toBeNull();
    expect(stub()).toBeInTheDocument();
  });

  it("opens by itself on a fresh install", () => {
    localStorage.clear();
    resetGuideForTests();
    renderColumn();
    expect(guide()).toBeInTheDocument();
    expect(stub()).toBeNull();
  });

  it("is not opened by itself for someone who had finished the old tour", () => {
    renderColumn();
    expect(guide()).toBeNull();
  });

  it("does not open by itself again once it was hidden", () => {
    localStorage.clear();
    resetGuideForTests();
    closeGuide();
    resetGuideForTests();
    renderColumn();
    expect(guide()).toBeNull();
    expect(stub()).toBeInTheDocument();
  });

  it("lets the queue win over it, and comes back when the queue closes", async () => {
    renderColumn();
    act(() => openGuide());

    act(() => setQueueOpen(true));
    expect(await screen.findByRole("complementary", { name: "Playback queue" })).toBeInTheDocument();
    expect(guide()).toBeNull();
    expect(stub()).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Close the queue" }));
    await waitFor(() => expect(queue()).toBeNull());
    expect(guide()).toBeInTheDocument();
  });

  it("closes on View > Track details, and shows Track details", () => {
    renderColumn();
    act(() => openGuide());

    act(() => emitShellCommand("toggle-inspector"));

    expect(screen.getByTestId("guide-open")).toHaveTextContent("false");
    expect(stub()).toBeInTheDocument();
  });

  it.each([
    ["Ctrl+I", { key: "i", ctrlKey: true }],
    ["Cmd+I", { key: "I", metaKey: true }],
  ])("%s closes it, and shows Track details", (_name, init) => {
    renderColumn();
    act(() => openGuide());

    fireEvent.keyDown(window, init);

    expect(screen.getByTestId("guide-open")).toHaveTextContent("false");
    expect(stub()).toBeInTheDocument();
  });

  it("leaves Ctrl+I alone while it is hidden, so Track details still hears it", () => {
    renderColumn();
    expect(fireEvent.keyDown(window, { key: "i", ctrlKey: true })).toBe(true);
  });

  it("opens Track details when it is closed by asking for it, not only uncovers it", async () => {
    // Track details says where it stands as it mounts: here, not showing (nothing selected yet).
    const toggle = vi.fn();
    function Inspector() {
      useEffect(() => {
        publishDetails({ open: false, toggle });
        return () => publishDetails(null);
      }, []);
      return <div>Track details stub</div>;
    }
    render(
      <ToastProvider>
        <RightColumn guide={<div>Guide stub</div>}>
          <Inspector />
        </RightColumn>
      </ToastProvider>,
    );
    act(() => openGuide());
    fireEvent.keyDown(window, { key: "i", ctrlKey: true });
    await waitFor(() => expect(toggle).toHaveBeenCalledTimes(1));

    // The same for the menu's View > Track details.
    toggle.mockClear();
    act(() => openGuide());
    act(() => emitShellCommand("toggle-inspector"));
    await waitFor(() => expect(toggle).toHaveBeenCalledTimes(1));
  });

  it("opens Track details from the header's own Details toggle, which the guide publishes", async () => {
    const toggle = vi.fn();
    function Inspector() {
      useEffect(() => {
        publishDetails({ open: false, toggle });
        return () => publishDetails(null);
      }, []);
      return <div>Track details stub</div>;
    }
    render(
      <ToastProvider>
        <DetailsToggle />
        <RightColumn guide={<div>Guide stub</div>}>
          <Inspector />
        </RightColumn>
      </ToastProvider>,
    );
    act(() => openGuide());
    // The header's toggle is the one the guide published; pressing it asks for Track details.
    fireEvent.click(await screen.findByRole("button", { name: "Track details" }));
    await waitFor(() => expect(toggle).toHaveBeenCalledTimes(1));
  });

  it("leaves Track details alone when it is already showing", async () => {
    const toggle = vi.fn();
    function Inspector() {
      useEffect(() => {
        publishDetails({ open: true, toggle });
        return () => publishDetails(null);
      }, []);
      return <div>Track details stub</div>;
    }
    render(
      <ToastProvider>
        <RightColumn guide={<div>Guide stub</div>}>
          <Inspector />
        </RightColumn>
      </ToastProvider>,
    );
    act(() => openGuide());
    fireEvent.keyDown(window, { key: "i", ctrlKey: true });
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
    expect(toggle).not.toHaveBeenCalled();
  });

  it("asking for the guide while the queue is open closes the queue, so the guide shows", async () => {
    renderColumn();
    act(() => setQueueOpen(true));
    expect(await screen.findByRole("complementary", { name: "Playback queue" })).toBeInTheDocument();

    act(() => openGuide());

    await waitFor(() => expect(queue()).toBeNull());
    expect(screen.getByTestId("open")).toHaveTextContent("false");
    expect(guide()).toBeInTheDocument();
  });
});
