/**
 * The registry is the single source of destinations (DEC-020). These tests
 * protect the properties the routes, the fallback rule and the sidebar all
 * rely on.
 *
 * They assert against the real registry rather than a fixture wherever they
 * can: the whole point of DEC-020 is that the real list is the contract, and a
 * fixture would keep passing while the real one drifted.
 */
import { describe, expect, it } from "vitest";

import * as navRegistry from "./navRegistry";
import {
  enabledDestinations,
  findDestinationById,
  findDestinationByPath,
  groupedDestinations,
  homeDestination,
  HOME_DESTINATION_ID,
  litDestination,
  NAV_DESTINATIONS,
  NAV_GROUPS,
  replacementFor,
  RETIRED_DESTINATIONS,
  retiredRedirects,
  type NavDestination,
  type RetiredDestination,
} from "./navRegistry";

describe("navRegistry", () => {
  it("declares unique ids", () => {
    const ids = NAV_DESTINATIONS.map((d) => d.id);
    expect(new Set(ids).size).toBe(ids.length);
  });

  it("declares unique paths", () => {
    // Two destinations on one path would make the stored id ambiguous when
    // reopening, and would make two sidebar entries light up at once.
    const paths = NAV_DESTINATIONS.map((d) => d.path);
    expect(new Set(paths).size).toBe(paths.length);
  });

  it("gives every destination a known group", () => {
    for (const destination of NAV_DESTINATIONS) {
      expect(NAV_GROUPS).toContain(destination.group);
    }
  });

  it("gives every destination a pixel icon, not a glyph (SHELL-09)", () => {
    // The DoD for SHELL-09: no Unicode glyphs left in primary navigation. The
    // icon-or-glyph union stays for secondary controls, which is what DEC-010
    // reserved it for.
    for (const destination of NAV_DESTINATIONS) {
      expect(destination.glyph).toBeUndefined();
      expect(destination.icon).toBeDefined();
    }
  });

  it("gives every destination exactly one of an icon or a glyph", () => {
    // The union makes "neither" a compile error, but "both" is expressible via
    // a cast and would render an icon while claiming a glyph.
    for (const destination of NAV_DESTINATIONS) {
      expect(Boolean(destination.icon) !== Boolean(destination.glyph)).toBe(true);
    }
  });

  it("declares a home destination that is enabled", () => {
    expect(homeDestination().id).toBe(HOME_DESTINATION_ID);
    expect(homeDestination().enabled).toBe(true);
  });

  it("makes the Library home (DEC-100)", () => {
    // Tools' landing page put a click between the user and their library on
    // every launch that fell back to it.
    expect(HOME_DESTINATION_ID).toBe("library");
    expect(homeDestination().path).toBe("/library");
  });

  it("throws when the home destination is missing", () => {
    // A shell that cannot resolve home renders nothing; better to fail loudly.
    const withoutHome: NavDestination[] = [
      { id: "x", label: "X", hint: "x", path: "/x", group: "library", glyph: "x", enabled: true },
    ];
    expect(() => homeDestination(withoutHome)).toThrow(/Home destination/);
  });

  it("declares the whole target IA, built or not", () => {
    // DEC-020: declared now, rendered when the phase that builds it flips the
    // flag. If these disappear, the registry has stopped describing the target.
    const declared = NAV_DESTINATIONS.map((d) => d.id);
    for (const id of ["library", "clean", "discover", "prepare"]) {
      expect(declared).toContain(id);
    }
  });

  it("has every declared destination built (PREP-10)", () => {
    // Library came on in LIBRARY-11, Clean in CLEAN-12, Discover in
    // DISCOVER-10 and Prepare, the last, in PREP-10.
    expect(NAV_DESTINATIONS.filter((d) => !d.enabled)).toEqual([]);
  });

  it("has Prepare enabled, in the Sets group, with its Sets as its pages (PREP-10)", () => {
    const prepare = findDestinationById("prepare")!;
    expect(prepare.enabled).toBe(true);
    expect(prepare.group).toBe("sets");
    expect(prepare.path).toBe("/prepare");
    expect(prepare.icon).toBe("prepare");
    // `/prepare/:setId` keeps Prepare lit and is remembered as Prepare.
    expect(prepare.nested).toBe(true);
  });

  it("has Statistics enabled after Keys, in Your library, as its own page (STATS-04, F1 B)", () => {
    const statistics = findDestinationById("statistics")!;
    expect(statistics.enabled).toBe(true);
    expect(statistics.group).toBe("library");
    expect(statistics.path).toBe("/statistics");
    expect(statistics.icon).toBe("statistics");
    const ids = NAV_DESTINATIONS.map((d) => d.id);
    expect(ids.indexOf("statistics")).toBe(ids.indexOf("keys") + 1);
  });

  it("has Discover enabled, in the Sets group, as its own page (DISCOVER-10)", () => {
    const discover = findDestinationById("discover")!;
    expect(discover.enabled).toBe(true);
    expect(discover.group).toBe("sets");
    expect(discover.path).toBe("/discover");
    expect(discover.icon).toBe("discover");
  });

  it("renders exactly what has been built", () => {
    // Tools and inCrate retired in DISCOVER-12 (DEC-100).
    const enabled = enabledDestinations().map((d) => d.id);
    expect(enabled).toEqual(["library", "clean", "keys", "statistics", "prepare", "discover", "settings"]);
  });

  describe("two sidebar groups (F1 B)", () => {
    it("declares the groups in the order the sidebar draws them", () => {
      expect([...NAV_GROUPS]).toEqual(["library", "sets", "system"]);
    });

    it("labels the two page groups, and leaves Settings' group unlabelled", () => {
      expect(groupedDestinations().map((entry) => [entry.group, entry.label])).toEqual([
        ["library", "Your library"],
        ["sets", "Sets and new music"],
        ["system", null],
      ]);
    });

    it("puts Library, Clean, Keys and Statistics under Your library, Prepare and Discover under the other", () => {
      const ids = (group: string) => groupedDestinations().find((e) => e.group === group)?.destinations.map((d) => d.id);
      expect(ids("library")).toEqual(["library", "clean", "keys", "statistics"]);
      expect(ids("sets")).toEqual(["prepare", "discover"]);
      expect(ids("system")).toEqual(["settings"]);
    });

    it("lists NAV_DESTINATIONS in the sidebar's own order", () => {
      expect(NAV_DESTINATIONS.map((d) => d.id)).toEqual(
        groupedDestinations().flatMap((entry) => entry.destinations.map((d) => d.id)),
      );
    });
  });

  describe("page keys (E3)", () => {
    it("numbers the pages in the sidebar's order, and gives Settings Ctrl+,", () => {
      expect(Object.fromEntries(NAV_DESTINATIONS.map((d) => [d.id, d.shortcut]))).toEqual({
        library: "Mod+1",
        clean: "Mod+2",
        keys: "Mod+3",
        statistics: "Mod+4",
        prepare: "Mod+5",
        discover: "Mod+6",
        settings: "Mod+,",
      });
    });

    it("never gives two pages one key", () => {
      const keys = NAV_DESTINATIONS.map((d) => d.shortcut);
      expect(new Set(keys).size).toBe(keys.length);
    });
  });

  describe("Collections left the sidebar (DEC-244)", () => {
    it("is no longer a destination", () => {
      expect(findDestinationById("collections")).toBeNull();
      expect(findDestinationByPath("/collections")).toBeNull();
    });

    it("is retired to the Library, so old links and a stored id land there", () => {
      expect(RETIRED_DESTINATIONS).toContainEqual({ id: "collections", path: "/collections", replacedBy: "library" });
      expect(replacementFor("collections")?.id).toBe("library");
      expect(retiredRedirects()).toContainEqual({ id: "collections", from: "/collections", to: "/library" });
    });
  });

  it("has no Tools group and no inCrate (DEC-100)", () => {
    expect(NAV_GROUPS).toEqual(["library", "sets", "system"]);
    const declared = NAV_DESTINATIONS.map((d) => d.id);
    expect(declared).not.toContain("tools");
    expect(declared).not.toContain("incrate");
    const labels = NAV_DESTINATIONS.map((d) => d.label);
    expect(labels).not.toContain("Tools");
    expect(labels).not.toContain("inCrate");
    expect(findDestinationByPath("/")).toBeNull();
    expect(findDestinationByPath("/incrate")).toBeNull();
  });

  it("no longer carries inKey or Results (DEC-071)", () => {
    const declared = NAV_DESTINATIONS.map((d) => d.id);
    expect(declared).not.toContain("match");
    expect(declared).not.toContain("results");
    expect(NAV_DESTINATIONS.map((d) => d.label)).not.toContain("inKey");
    expect(findDestinationByPath("/match")).toBeNull();
    expect(findDestinationByPath("/results")).toBeNull();
  });

  it("looks destinations up by id and by path", () => {
    expect(findDestinationById("discover")?.path).toBe("/discover");
    expect(findDestinationByPath("/discover")?.id).toBe("discover");
  });

  it("returns null for unknown lookups", () => {
    expect(findDestinationById("nope")).toBeNull();
    expect(findDestinationById(null)).toBeNull();
    expect(findDestinationByPath("/nope")).toBeNull();
  });

  it("does not treat a path with a query string as a match", () => {
    // Callers pass a pathname; `/results?filter=needs_review` is still Results
    // and the caller strips the query, so an accidental full-URL lookup must
    // not silently half-work.
    expect(findDestinationByPath("/library?q=house")).toBeNull();
  });
});

describe("retired destinations (DEC-071, DEC-100)", () => {
  it("sends inKey and Results to Clean", () => {
    expect(replacementFor("match")?.id).toBe("clean");
    expect(replacementFor("results")?.id).toBe("clean");
  });

  it("sends inCrate to Discover, and Tools to the Library (DEC-100)", () => {
    expect(replacementFor("incrate")?.id).toBe("discover");
    expect(replacementFor("tools")?.id).toBe("library");
  });

  it("gives the router one redirect per retired path", () => {
    expect(retiredRedirects()).toEqual([
      { id: "match", from: "/match", to: "/clean" },
      { id: "results", from: "/results", to: "/clean" },
      { id: "incrate", from: "/incrate", to: "/discover" },
      { id: "tools", from: "/", to: "/library" },
      { id: "collections", from: "/collections", to: "/library" },
    ]);
  });

  it("never reuses a live destination's id or path", () => {
    // A retired entry that shadowed a live one would redirect a real page away.
    const ids = new Set(NAV_DESTINATIONS.map((d) => d.id));
    const paths = new Set(NAV_DESTINATIONS.map((d) => d.path));
    for (const retired of RETIRED_DESTINATIONS) {
      expect(ids.has(retired.id)).toBe(false);
      expect(paths.has(retired.path)).toBe(false);
    }
  });

  it("names a replacement that is declared and enabled", () => {
    for (const retired of RETIRED_DESTINATIONS) {
      expect(findDestinationById(retired.replacedBy)?.enabled).toBe(true);
    }
  });

  it("answers nothing for an id that was never retired", () => {
    expect(replacementFor("library")).toBeNull();
    expect(replacementFor("nope")).toBeNull();
    expect(replacementFor(null)).toBeNull();
  });

  it("does not redirect to a replacement that is switched off", () => {
    // A downgrade, or a phase flag turned off: home is better than a route to
    // a page nothing renders.
    const retired: RetiredDestination[] = [{ id: "old", path: "/old", replacedBy: "new" }];
    const destinations: NavDestination[] = [
      { id: "library", label: "Library", hint: "x", path: "/library", group: "library", icon: "library", enabled: true },
      { id: "new", label: "New", hint: "x", path: "/new", group: "library", icon: "clean", enabled: false },
    ];
    expect(replacementFor("old", destinations, retired)).toBeNull();
    expect(retiredRedirects(destinations, retired)).toEqual([]);
  });
});

describe("groupedDestinations", () => {
  it("returns groups in declared order", () => {
    const groups = groupedDestinations().map((entry) => entry.group);
    expect(groups).toEqual([...groups].sort((a, b) => NAV_GROUPS.indexOf(a) - NAV_GROUPS.indexOf(b)));
  });

  it("drops groups with nothing enabled in them", () => {
    // A group with everything in it disabled must not render as an empty
    // heading with a divider under it. Asserted through the list-argument seam
    // rather than against the live registry, which has had an enabled
    // workspace destination since LIBRARY-11.
    const noWorkspace = NAV_DESTINATIONS.map((d) =>
      d.group !== "system" ? { ...d, enabled: false } : d,
    );
    expect(groupedDestinations(noWorkspace).map((entry) => entry.group)).toEqual(["system"]);
  });

  it("contains only enabled destinations", () => {
    for (const entry of groupedDestinations()) {
      for (const destination of entry.destinations) {
        expect(destination.enabled).toBe(true);
      }
    }
  });

  it("includes every enabled destination exactly once", () => {
    const grouped = groupedDestinations().flatMap((entry) => entry.destinations.map((d) => d.id));
    expect([...grouped].sort()).toEqual(enabledDestinations().map((d) => d.id).sort());
  });

  it("shows a workspace group as soon as one of its destinations is enabled", () => {
    // The one-flag promise of DEC-020, which LIBRARY-11 collected: turning
    // Library on is the whole of what it took to give the sidebar a Workspace
    // group. Driven from an all-disabled list so the test still shows the
    // transition rather than restating today's registry.
    const noWorkspace = NAV_DESTINATIONS.map((d) =>
      d.group !== "system" ? { ...d, enabled: false } : d,
    );
    expect(groupedDestinations(noWorkspace).map((e) => e.group)).not.toContain("library");

    const withLibrary = noWorkspace.map((d) =>
      d.id === "library" ? { ...d, enabled: true } : d,
    );
    const entries = groupedDestinations(withLibrary);

    expect(entries.map((entry) => entry.group)).toEqual(["library", "system"]);
    expect(entries[0]?.destinations.map((d) => d.id)).toEqual(["library"]);
  });

  describe("hints and the library-first pages (NAV-1, NAV-5)", () => {
    it("gives every destination the one-line hint the sidebar shows (NAV-1)", () => {
      const hints = Object.fromEntries(NAV_DESTINATIONS.map((d) => [d.id, d.hint]));
      expect(hints).toEqual({
        library: "Your Rekordbox tracks",
        keys: "The keys in your playlists, Collections and Sets",
        clean: "Match on Beatport, find missing files and duplicates",
        discover: "Find new music",
        prepare: "Plan a Set",
        statistics: "See what you play most and how your library is made up",
        settings: "Look, sound, accounts",
      });
    });

    it("writes the hints without a final period and in American spelling", () => {
      for (const destination of NAV_DESTINATIONS) {
        expect(destination.hint).not.toMatch(/\.$/);
        expect(destination.hint).not.toMatch(/colour|behaviour|organis|analys/i);
      }
    });

    it("does not mark any page as needing a library: an empty library dims nothing (C144)", () => {
      for (const destination of NAV_DESTINATIONS) {
        expect("needsLibrary" in destination).toBe(false);
      }
      expect(Object.keys(navRegistry)).not.toContain("EMPTY_LIBRARY_LINE");
    });

    it("capitalises the app's own nouns in every hint (C160)", () => {
      for (const destination of NAV_DESTINATIONS) {
        expect(destination.hint).not.toMatch(/\b(set|sets|collection|collections)\b/);
      }
    });

    it("declares Keys at the top level, after Clean (PAGES-16, C26, DEC-271)", () => {
      const keys = findDestinationById("keys")!;
      expect(keys).toMatchObject({
        label: "Keys",
        path: "/keys",
        group: "library",
        icon: "keys",
        enabled: true,
      });
      const ids = NAV_DESTINATIONS.map((d) => d.id);
      expect(ids.indexOf("keys")).toBe(ids.indexOf("clean") + 1);
    });

    it("keeps Settings last, in its own group, for the pinned bottom (NAV-6)", () => {
      const groups = groupedDestinations();
      expect(groups.at(-1)?.destinations.map((d) => d.id)).toEqual(["settings"]);
    });
  });
});

describe("the page the sidebar lights (C221)", () => {
  it("is the page's own destination", () => {
    expect(litDestination("/discover", null)?.id).toBe("discover");
    expect(litDestination("/library", { from: "discover" })?.id).toBe("library");
  });

  it("is the page a sub-page was opened from, named in the route state", () => {
    expect(litDestination("/discover/artist/abc", { from: "library" })?.id).toBe("library");
    expect(litDestination("/discover/similar/12", { from: "prepare" })?.id).toBe("prepare");
  });

  it("falls back to the owner when nothing, or nothing known, says where it came from", () => {
    expect(litDestination("/discover/artist/abc", null)?.id).toBe("discover");
    expect(litDestination("/discover/artist/abc", {})?.id).toBe("discover");
    expect(litDestination("/discover/artist/abc", { from: "nowhere" })?.id).toBe("discover");
    expect(litDestination("/discover/artist/abc", "library")?.id).toBe("discover");
  });

  it("lights nothing for a path that belongs to no page", () => {
    expect(litDestination("/nowhere", { from: "library" })).toBeNull();
  });
});
