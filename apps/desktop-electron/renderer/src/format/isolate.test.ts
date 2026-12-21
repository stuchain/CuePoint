import { describe, expect, it } from "vitest";

import { isolate } from "./isolate";

describe("isolate (A7)", () => {
  it("wraps a name in first-strong isolate and pop marks", () => {
    expect(isolate("שלום")).toBe("\u2068שלום\u2069");
  });
});
