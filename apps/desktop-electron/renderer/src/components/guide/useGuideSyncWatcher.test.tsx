import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, render } from "@testing-library/react";

import { resetJobsStoreForTests } from "../../api/jobsStore";
import { GuideSyncWatcher } from "./useGuideSyncWatcher";
import { finishGuide, resetGuideForTests } from "./guideState";

const finished: Array<(job: { id: string; type: string }) => void> = [];

vi.mock("../../api/jobsStore", async (original) => ({
  ...(await original<typeof import("../../api/jobsStore")>()),
  onJobFinished: (listener: (job: { id: string; type: string }) => void) => {
    finished.push(listener);
    return () => {
      finished.splice(finished.indexOf(listener), 1);
    };
  },
}));

let getJobResults: ReturnType<typeof vi.fn>;

const stored = () => JSON.parse(localStorage.getItem("cuepoint-guide") ?? "{}") as { synced?: number | null };

async function ends(job: { id: string; type: string }) {
  await act(async () => {
    for (const listener of [...finished]) listener(job);
  });
}

beforeEach(() => {
  localStorage.clear();
  finished.length = 0;
  resetGuideForTests();
  getJobResults = vi.fn();
  (window as unknown as { cuepoint?: unknown }).cuepoint = { getJobResults };
});

afterEach(() => {
  delete (window as unknown as { cuepoint?: unknown }).cuepoint;
  resetJobsStoreForTests();
});

describe("the guide's sync watcher", () => {
  it("remembers a Sync to files that wrote files", async () => {
    getJobResults.mockResolvedValue({ result: { preview_id: "p1", written: 22 } });
    render(<GuideSyncWatcher />);
    await ends({ id: "j1", type: "tag_write" });
    expect(getJobResults).toHaveBeenCalledWith("j1");
    expect(stored().synced).toBe(22);
  });

  it("looks at the result of a job that ended before its type was seen", async () => {
    getJobResults.mockResolvedValue({ result: { preview_id: "p1", written: 3 } });
    render(<GuideSyncWatcher />);
    await ends({ id: "j2", type: "" });
    expect(stored().synced).toBe(3);
  });

  it("ignores other jobs, and syncs that wrote nothing", async () => {
    getJobResults.mockResolvedValue({ result: { preview_id: "p1", written: 0 } });
    render(<GuideSyncWatcher />);
    await ends({ id: "j3", type: "clean_match" });
    expect(getJobResults).not.toHaveBeenCalled();
    await ends({ id: "j4", type: "tag_write" });
    expect(stored().synced ?? null).toBeNull();
  });

  it("listens once however many parts read the guide, and stops when the guide is finished", async () => {
    const view = render(
      <>
        <GuideSyncWatcher />
      </>,
    );
    expect(finished).toHaveLength(1);
    act(() => finishGuide());
    expect(finished).toHaveLength(0);
    view.unmount();
  });
});
