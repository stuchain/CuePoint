import { afterEach, describe, expect, it } from "vitest";

import { OUTAGE_PARTWAY_MESSAGE } from "../api/userMessage";
import { followJob } from "../screens/library/followJob";
import { jobErrorMessage } from "../screens/library/libraryFormat";
import { fakeFacade } from "./fakeFacade.testFixture";
import { EXPECTED_JOB_ERROR_CODES, cancelledError, jobFailureError, refusalError } from "./expected";
import { lastReportId, reportUnexpected, resetRendererReporting, setupRendererReporting } from "./reporting";

async function started() {
  const sdk = fakeFacade();
  await setupRendererReporting({
    sdk,
    bridge: { errorReporting: { get: async () => ({ enabled: true, configured: true }), set: async (enabled) => ({ enabled }) } },
  });
  return sdk;
}

afterEach(() => resetRendererReporting());

describe("a refusal the page throws as an error", () => {
  it("is not reported", async () => {
    const sdk = await started();
    expect(reportUnexpected(refusalError("Beatport is busy.", "DISCOVER_BUSY"))).toBeNull();
    expect(sdk.exceptions).toEqual([]);
  });
});

describe("a job lost to an outage", () => {
  it("is not reported when the code is UNAVAILABLE", async () => {
    const sdk = await started();
    expect(reportUnexpected(jobFailureError("lost", { code: "UNAVAILABLE", message: "lost" }))).toBeNull();
    expect(sdk.exceptions).toEqual([]);
  });

  it("is not reported when following the job failed with 'fetch failed'", async () => {
    const sdk = await started();
    (window as unknown as { cuepoint?: unknown }).cuepoint = {
      getJob: async () => {
        throw new Error("fetch failed");
      },
    };
    try {
      const finished = await followJob("job-1").finished;
      expect(finished.state).toBe("failed");
      const error = jobFailureError(jobErrorMessage(finished.error), finished.error);
      expect(error.message).toBe(OUTAGE_PARTWAY_MESSAGE);
      expect(reportUnexpected(error)).toBeNull();
      expect(sdk.exceptions).toEqual([]);
    } finally {
      delete (window as unknown as { cuepoint?: unknown }).cuepoint;
    }
  });
});

describe("a failed job the page throws as an error", () => {
  it("is not reported when its code is one the user owns (DEC-153)", async () => {
    const sdk = await started();
    for (const code of ["BEATPORT_REJECTED", "LIBRARY_NOT_IMPORTED", "LIBRARY_XML_TOO_LARGE", "source_missing", "TAG_WRITE_PREVIEW_NOT_FOUND"]) {
      expect(reportUnexpected(jobFailureError(`failed ${code}`, { code, message: "x" }))).toBeNull();
    }
    expect(sdk.exceptions).toEqual([]);
  });

  it("is not reported again when the engine reported it, and its id becomes the last report", async () => {
    const sdk = await started();
    const reportId = "d".repeat(32);
    const error = jobFailureError("The tag write failed.", { code: "TAG_WRITE_FAILED", message: "x", report_id: reportId });
    expect(reportUnexpected(error)).toBeNull();
    expect(sdk.exceptions).toEqual([]);
    expect(lastReportId()).toBe(reportId);
  });

  it("is reported once when it is an ordinary failure with no report id", async () => {
    const sdk = await started();
    expect(reportUnexpected(jobFailureError("The tag write failed.", { code: "JOB_FAILED", message: "x" }))).not.toBeNull();
    expect(sdk.exceptions).toHaveLength(1);
  });
});

describe("a job the user stopped", () => {
  it("is not reported", async () => {
    const sdk = await started();
    expect(reportUnexpected(cancelledError("Stopped before it had an answer."))).toBeNull();
    expect(sdk.exceptions).toEqual([]);
  });
});

// The engine's list arrived with REPORT-03; a tree without it has nothing to compare with.
const engineFile = import.meta.glob<string>("../../../../../src/cuepoint/reporting/expected.py", {
  query: "?raw",
  import: "default",
  eager: true,
});
const expectedPy = Object.values(engineFile)[0];

describe("the expected job codes", () => {
  it.skipIf(expectedPy === undefined)("are the engine's, spelled the same", () => {
    // A Windows checkout has CRLF line ends; without this the first block runs on into the next.
    const py = expectedPy!.replace(/\r\n/g, "\n");
    const block = (name: string): string[] => {
      const start = py.indexOf(`${name}: frozenset[str] = frozenset(`);
      const end = py.indexOf("\n)\n", start);
      expect(start).toBeGreaterThanOrEqual(0);
      expect(end).toBeGreaterThan(start);
      return [...py.slice(start, end).matchAll(/^\s+"([^"]+)",/gm)].map((m) => m[1]!);
    };
    // A code can be in both engine lists (DB_SCHEMA_TOO_NEW is a job's and a route's); count it once.
    const engine = [
      ...new Set([...block("EXPECTED_JOB_ERROR_CODES"), ...block("EXPECTED_ROUTE_ERROR_CODES")]),
    ].sort();
    expect([...EXPECTED_JOB_ERROR_CODES].sort()).toEqual(engine);
  });
});
