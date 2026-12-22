import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  BeatportAuth,
  type BeatportAuthOptions,
  REFRESH_WAIT_MS,
  OFFLINE_POLL_MS,
  RENEW_BACKOFF_MS,
  SESSION_READ_TIMEOUT_MS,
  SITE_SIGNED_OUT_RETRY_MS,
  SAME_TOKEN_GRACE_MS,
  SESSION_POLL_MS,
  VERIFY_BACKOFF_MS,
  type EnginePort,
  type SignInHost,
  type SignInSurface,
  type TokenStoreLike,
} from "./beatportAuth";
import { BeatportSignInLog, type SignInLogFs } from "./beatportSignInLog";
import { REFRESH_FLOOR_MS, type BeatportAuthStatus, type StoredBeatportToken } from "./beatportAuthRules";

/**
 * The sign-in's logic, with a fake window, store, engine and Beatport (C12).
 *
 * The window is a surface the test pushes bearers and session JSON into; Beatport is a table of
 * what the introspection says about each token.
 */

const T0 = Date.parse("2026-03-01T12:00:00Z");
const HOUR = 3600_000;

class FakeSurface implements SignInSurface {
  constructor(private readonly host: FakeHost) {}
  bearer: Array<(t: string) => void> = [];
  closedListeners: Array<() => void> = [];
  session: unknown = null;
  closed = false;
  onBearer(l: (t: string) => void) {
    this.bearer.push(l);
  }
  onClosed(l: () => void) {
    this.closedListeners.push(l);
  }
  async fetchSessionJson() {
    return this.session ?? this.host.peek();
  }
  close() {
    this.closed = true;
    for (const l of this.closedListeners) l();
  }
  sendBearer(token: string) {
    for (const l of this.bearer) l(token);
  }
}

class FakeHost implements SignInHost {
  opened: Array<{ visible: boolean; surface: FakeSurface }> = [];
  cleared = 0;
  /** What the windowless session read returns: a value, a function of the call number, or an Error. */
  session: unknown = null;
  sessionReads = 0;
  /** Runs when a window opens, to script what the page does. */
  onOpen: (surface: FakeSurface, visible: boolean) => void = () => undefined;
  open({ visible }: { visible: boolean }) {
    const surface = new FakeSurface(this);
    this.opened.push({ visible, surface });
    queueMicrotask(() => this.onOpen(surface, visible));
    return surface;
  }
  /** The scripted session value at this read count, without counting a read (a window's page reads it). */
  peek(): unknown {
    return typeof this.session === "function" ? (this.session as (n: number) => unknown)(this.sessionReads) : this.session;
  }
  async fetchSessionJson() {
    this.sessionReads += 1;
    const value = this.peek();
    if (value instanceof Error) throw value;
    return value;
  }
  async clearData() {
    this.cleared += 1;
  }
}

class FakeStore implements TokenStoreLike {
  value: StoredBeatportToken | null = null;
  secure = true;
  saves = 0;
  secureAsks = 0;
  isSecure() {
    this.secureAsks += 1;
    return this.secure;
  }
  canKeep() {
    return this.secure;
  }
  load() {
    return this.value;
  }
  save(stored: StoredBeatportToken) {
    this.value = stored;
    this.saves += 1;
    return this.secure;
  }
  clear() {
    this.value = null;
  }
}

class FakeEngine implements EnginePort {
  session: Array<string | null> = [];
  expiries: Array<string | null | undefined> = [];
  legacy: string | null = null;
  blanked = 0;
  async setSession(token: string | null, expiresAt?: string | null) {
    this.session.push(token);
    this.expiries.push(expiresAt);
  }
  async takeLegacy() {
    return { token: this.legacy };
  }
  async blankLegacy() {
    this.blanked += 1;
    this.legacy = null;
  }
}

interface Introspection {
  status?: number;
  body?: unknown;
  /** A text body sent as it is (not JSON), with `contentType`: an HTML challenge page, say. */
  raw?: string;
  contentType?: string;
}

/** What Beatport says about a token: one answer, or a function of how many times it was asked. */
type Answer = Introspection | ((askedBefore: number) => Introspection);

function setup(table: Record<string, Answer> = {}, extra: Partial<BeatportAuthOptions> = {}) {
  const host = new FakeHost();
  const store = new FakeStore();
  const engine = new FakeEngine();
  const broadcasts: BeatportAuthStatus[] = [];
  const seenTokens: string[] = [];
  const introspected: string[] = [];
  let env = false;
  const fetchImpl = vi.fn(async (_url: string | URL | Request, init?: RequestInit) => {
    const bearer = String((init?.headers as Record<string, string>).Authorization).replace("Bearer ", "");
    const askedBefore = introspected.filter((asked) => asked === bearer).length;
    introspected.push(bearer);
    const answer = table[bearer] ?? { status: 401 };
    const entry = typeof answer === "function" ? answer(askedBefore) : answer;
    if (entry.raw !== undefined) {
      return new Response(entry.raw, { status: entry.status ?? 200, headers: { "content-type": entry.contentType ?? "text/html" } });
    }
    return new Response(JSON.stringify(entry.body ?? {}), { status: entry.status ?? 200 });
  });
  const auth = new BeatportAuth({
    host,
    store,
    engine,
    fetch: fetchImpl as unknown as typeof fetch,
    apiBase: "https://api.beatport.com/v4",
    envTokenSet: () => env,
    broadcast: (s) => broadcasts.push(s),
    onToken: (t) => seenTokens.push(t),
    ...extra,
  });
  return {
    auth,
    host,
    store,
    engine,
    broadcasts,
    seenTokens,
    introspected,
    fetchImpl,
    setEnv: (value: boolean) => {
      env = value;
    },
  };
}

const user = (exp: number, extra: Record<string, unknown> = {}) => ({
  body: { active: true, username: "anna", exp: Math.floor(exp / 1000), ...extra },
});

beforeEach(() => {
  vi.useFakeTimers({ now: T0 });
});
afterEach(() => {
  vi.useRealTimers();
});

describe("signing in", () => {
  it("takes a token from the API header, checks it, stores it and closes the window", async () => {
    const t = setup({ "user-token-abcd": user(T0 + 10 * HOUR) });
    t.host.onOpen = (surface) => surface.sendBearer("user-token-abcd");

    const status = await t.auth.signIn();

    expect(t.host.opened).toHaveLength(1);
    expect(t.host.opened[0]!.visible).toBe(true);
    expect(t.host.opened[0]!.surface.closed).toBe(true);
    expect(t.introspected).toEqual(["user-token-abcd"]);
    expect(t.store.value).toEqual({
      token: "user-token-abcd",
      expires_at: new Date(T0 + 10 * HOUR).toISOString(),
      source: "signin",
    });
    expect(t.engine.session).toEqual(["user-token-abcd"]);
    expect(status).toEqual({
      state: "signed_in",
      masked: "••••abcd",
      expires_at: new Date(T0 + 10 * HOUR).toISOString(),
      secure_storage: true,
    });
    expect(t.broadcasts.at(-1)).toEqual(status);
    expect(t.seenTokens).toContain("user-token-abcd");
  });

  it("takes a token from the website's session JSON when no header shows", async () => {
    const t = setup({ "from-session-wxyz": user(T0 + 9 * HOUR) });
    t.host.onOpen = (surface) => {
      surface.session = { user: { name: "anna" }, accessToken: "from-session-wxyz" };
    };

    const run = t.auth.signIn();
    await vi.advanceTimersByTimeAsync(SESSION_POLL_MS + 10);
    const status = await run;

    expect(status.state).toBe("signed_in");
    expect(t.store.value?.token).toBe("from-session-wxyz");
    expect(t.engine.session).toEqual(["from-session-wxyz"]);
  });

  it("reads the expiry from the session JSON when the introspection gives none", async () => {
    const t = setup({ "from-session-wxyz": { body: { active: true, user_id: 7 } } });
    t.host.onOpen = (surface) => {
      surface.session = { access_token: "from-session-wxyz", accessTokenExpires: "2026-03-01T20:00:00Z" };
    };
    const run = t.auth.signIn();
    await vi.advanceTimersByTimeAsync(SESSION_POLL_MS + 10);
    await run;
    expect(t.store.value?.expires_at).toBe("2026-03-01T20:00:00.000Z");
  });

  it("ignores a guest token and waits for the user's", async () => {
    const t = setup({
      "guest-token-0000": { body: { active: true, scope: "app:prostore user:anon" } },
      "user-token-1111": user(T0 + 10 * HOUR),
    });
    t.host.onOpen = (surface) => {
      surface.sendBearer("guest-token-0000");
      setTimeout(() => surface.sendBearer("user-token-1111"), 5000);
    };

    const run = t.auth.signIn();
    await vi.advanceTimersByTimeAsync(100);
    expect(t.store.value).toBeNull();
    expect(t.engine.session).toEqual([]);
    expect(t.host.opened[0]!.surface.closed).toBe(false);

    await vi.advanceTimersByTimeAsync(5000);
    const status = await run;
    expect(status.state).toBe("signed_in");
    expect(t.store.value?.token).toBe("user-token-1111");
    expect(t.introspected).toEqual(["guest-token-0000", "user-token-1111"]);
  });

  it("checks a token once per definite no, however often the site repeats it", async () => {
    const t = setup({
      "guest-token-0000": { body: { active: true, scope: "app:prostore user:anon", username: "x" } },
      "dead-token-1111": { status: 401 },
    });
    t.host.onOpen = (surface) => {
      for (let i = 0; i < 5; i++) {
        surface.sendBearer("guest-token-0000");
        surface.sendBearer("dead-token-1111");
      }
      surface.session = { access_token: "guest-token-0000" };
    };
    void t.auth.signIn();
    await vi.advanceTimersByTimeAsync(SESSION_POLL_MS * 3);
    expect(t.introspected).toEqual(["guest-token-0000", "dead-token-1111"]);
  });

  it("regression: C20 asks once about a 401 token and about an inactive one, however often they repeat", async () => {
    const t = setup({
      "gone-token-0000": { status: 401 },
      "off-token-1111": { body: { active: false, scope: "user:dj", username: "x" } },
    });
    t.host.onOpen = (surface) => {
      surface.sendBearer("gone-token-0000");
      surface.sendBearer("off-token-1111");
    };
    void t.auth.signIn();
    for (let i = 0; i < 6; i++) {
      t.host.opened[0]!.surface.sendBearer("gone-token-0000");
      t.host.opened[0]!.surface.sendBearer("off-token-1111");
      await vi.advanceTimersByTimeAsync(SESSION_POLL_MS);
    }
    expect(t.introspected).toEqual(["gone-token-0000", "off-token-1111"]);
    expect(t.store.value).toBeNull();
  });

  it("regression: C20 signs in on a user token whose introspection has no `active`", async () => {
    const t = setup({ "user-token-abcd": { body: { scope: "app:prostore user:dj", user_id: 7, exp: null } } });
    t.host.onOpen = (surface) => surface.sendBearer("user-token-abcd");
    const status = await t.auth.signIn();
    expect(status.state).toBe("signed_in");
    expect(t.host.opened[0]!.surface.closed).toBe(true);
    expect(t.store.value?.source).toBe("signin");
    expect(t.engine.session).toEqual(["user-token-abcd"]);
  });

  it("regression: C20 a 403 does not lose the token: it is asked again after the backoff", async () => {
    const t = setup({
      "user-token-abcd": (before) => (before === 0 ? { status: 403, raw: "<html>blocked</html>" } : user(T0 + 10 * HOUR)),
    });
    t.host.onOpen = (surface) => surface.sendBearer("user-token-abcd");
    const run = t.auth.signIn();
    await vi.advanceTimersByTimeAsync(VERIFY_BACKOFF_MS[0]! - 100);
    expect(t.introspected).toEqual(["user-token-abcd"]);
    expect(t.store.value).toBeNull();
    await vi.advanceTimersByTimeAsync(200);
    expect((await run).state).toBe("signed_in");
    expect(t.introspected).toEqual(["user-token-abcd", "user-token-abcd"]);
    expect(t.host.opened[0]!.surface.closed).toBe(true);
  });

  it("regression: C20 an HTML answer is not latched and is re-asked at 2, 5 then 15 s, not at every poll", async () => {
    const t = setup({ "user-token-abcd": { raw: "<html>challenge</html>", contentType: "text/html" } });
    t.host.onOpen = (surface) => {
      surface.sendBearer("user-token-abcd");
      surface.session = { access_token: "user-token-abcd" };
    };
    void t.auth.signIn();
    const counts: number[] = [];
    let elapsed = 0;
    for (const mark of [1_900, 2_100, 6_900, 7_100, 21_900, 22_100, 51_900, 52_100]) {
      await vi.advanceTimersByTimeAsync(mark - elapsed);
      elapsed = mark;
      counts.push(t.introspected.length);
    }
    // asked at 0 s, 2 s, 7 s (2+5), 22 s (2+5+15), 52 s (…+30)
    expect(counts).toEqual([1, 2, 2, 3, 3, 4, 4, 5]);
    expect(t.store.value).toBeNull();
  });

  it("backs off after a 5xx as it does after a 403", async () => {
    const t = setup({ "user-token-abcd": { status: 503, raw: "unavailable", contentType: "text/plain" } });
    t.host.onOpen = (surface) => surface.sendBearer("user-token-abcd");
    void t.auth.signIn();
    await vi.advanceTimersByTimeAsync(1_900);
    expect(t.introspected).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(200);
    expect(t.introspected).toHaveLength(2);
  });

  it("asks again about a token it could not check", async () => {
    const t = setup();
    let calls = 0;
    t.fetchImpl.mockImplementation(async () => {
      calls += 1;
      if (calls === 1) throw new Error("offline");
      return new Response(JSON.stringify({ active: true, username: "anna" }), { status: 200 });
    });
    t.host.onOpen = (surface) => {
      surface.session = { access_token: "flaky-token-9999" };
    };
    const run = t.auth.signIn();
    await vi.advanceTimersByTimeAsync(SESSION_POLL_MS * 2 + 10);
    expect((await run).state).toBe("signed_in");
    expect(calls).toBe(2);
  });

  it("stays signed out when the window is closed first", async () => {
    const t = setup();
    t.host.onOpen = (surface) => queueMicrotask(() => surface.close());
    const status = await t.auth.signIn();
    expect(status.state).toBe("signed_out");
    expect(t.store.saves).toBe(0);
    expect(t.engine.session).toEqual([]);
  });

  it("shares one window between two calls", async () => {
    const t = setup({ "user-token-abcd": user(T0 + HOUR) });
    t.host.onOpen = (surface) => surface.sendBearer("user-token-abcd");
    await Promise.all([t.auth.signIn(), t.auth.signIn()]);
    expect(t.host.opened).toHaveLength(1);
  });

  it("opens nothing when the environment holds the token", async () => {
    const t = setup();
    t.setEnv(true);
    const status = await t.auth.signIn();
    expect(status.state).toBe("env");
    expect(t.host.opened).toHaveLength(0);
  });

  it("signs in for this run when saving the token throws, and tells the engine", async () => {
    const t = setup({ "user-token-abcd": user(T0 + HOUR) });
    t.store.save = (stored: StoredBeatportToken) => {
      t.store.value = stored;
      throw new Error("encrypt failed");
    };
    t.host.onOpen = (surface) => surface.sendBearer("user-token-abcd");
    expect((await t.auth.signIn()).state).toBe("signed_in");
    expect(t.engine.session).toEqual(["user-token-abcd"]);
  });

  it("still reports signed in when the engine cannot be told", async () => {
    const t = setup({ "user-token-abcd": user(T0 + HOUR) });
    t.engine.setSession = async () => {
      throw new Error("engine down");
    };
    t.host.onOpen = (surface) => surface.sendBearer("user-token-abcd");
    expect((await t.auth.signIn()).state).toBe("signed_in");
  });
});

describe("which token is a user's", () => {
  it("takes the user's token when the anonymous one arrives first", async () => {
    const t = setup({
      "anon-token-0000": {
        body: {
          active: true,
          scope: "app:prostore user:anon",
          user_id: { id: 1, name: "x" },
          username: "x",
          exp: null,
        },
      },
      "user-token-1111": user(T0 + 10 * HOUR, { scope: "app:prostore user:dj" }),
    });
    t.host.onOpen = (surface) => {
      surface.sendBearer("anon-token-0000");
      setTimeout(() => surface.sendBearer("user-token-1111"), 1000);
    };
    const run = t.auth.signIn();
    await vi.advanceTimersByTimeAsync(1500);
    expect((await run).state).toBe("signed_in");
    expect(t.store.value?.token).toBe("user-token-1111");
    expect(t.introspected).toEqual(["anon-token-0000", "user-token-1111"]);
  });
});

describe("when the introspection gives no end", () => {
  it("falls back to expires_in, then the session JSON, then a default hour", async () => {
    const withIn = setup({ "tok-in-aaaa": { body: { active: true, username: "a", exp: null, expires_in: 7200 } } });
    withIn.host.onOpen = (s) => s.sendBearer("tok-in-aaaa");
    await withIn.auth.signIn();
    expect(withIn.store.value?.expires_at).toBe(new Date(T0 + 7200_000).toISOString());

    const viaSession = setup({ "tok-ses-bbbb": { body: { active: true, username: "a", exp: null } } });
    viaSession.host.onOpen = (s) => {
      s.sendBearer("tok-ses-bbbb");
      s.session = { user: { accessToken: "tok-ses-bbbb", accessTokenExpires: "2026-03-01T18:00:00Z" } };
    };
    // The poll also finds the token; either path ends with the session's end for it.
    viaSession.host.session = { user: { accessToken: "tok-ses-bbbb", accessTokenExpires: "2026-03-01T18:00:00Z" } };
    await viaSession.auth.signIn();
    expect(viaSession.store.value?.expires_at).toBe("2026-03-01T18:00:00.000Z");

    const bare = setup({ "tok-bare-cccc": { body: { active: true, username: "a", exp: null } } });
    bare.host.onOpen = (s) => s.sendBearer("tok-bare-cccc");
    await bare.auth.signIn();
    // The default is ten minutes, and a renewal probe is always on the calendar.
    expect(bare.store.value?.expires_at).toBe(new Date(T0 + 10 * MIN).toISOString());
    bare.host.sessionReads = 0;
    await vi.advanceTimersByTimeAsync(9 * MIN + 1000);
    expect(bare.host.sessionReads).toBe(1);
  });

  it("reads the end of a JWT-shaped token", async () => {
    const payload = Buffer.from(JSON.stringify({ exp: Math.floor((T0 + 5 * HOUR) / 1000) })).toString("base64url");
    const jwt = `eyJhbGciOiJIUzI1NiJ9.${payload}.sig`;
    const t = setup({ [jwt]: { body: { active: true, username: "a", exp: null } } });
    t.host.onOpen = (s) => s.sendBearer(jwt);
    await t.auth.signIn();
    expect(t.store.value?.expires_at).toBe(new Date(T0 + 5 * HOUR).toISOString());
  });
});

describe("a sign-out or a paste while a token is being checked", () => {
  it("wins: the token that was being checked is not stored", async () => {
    const t = setup({ "user-token-abcd": user(T0 + HOUR) });
    let release!: () => void;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const original = t.fetchImpl.getMockImplementation()!;
    t.fetchImpl.mockImplementation(async (...args) => {
      await gate;
      return original(...args);
    });
    t.host.onOpen = (s) => s.sendBearer("user-token-abcd");

    const run = t.auth.signIn();
    await vi.advanceTimersByTimeAsync(10);
    await t.auth.signOut();
    release();
    await run;

    expect(t.store.value).toBeNull();
    expect(t.engine.session.at(-1)).toBeNull();
    expect(t.auth.status().state).toBe("signed_out");

    // The same for a pasted token.
    const p = setup({ "user-token-abcd": user(T0 + HOUR) });
    let release2!: () => void;
    const gate2 = new Promise<void>((resolve) => {
      release2 = resolve;
    });
    const original2 = p.fetchImpl.getMockImplementation()!;
    p.fetchImpl.mockImplementation(async (...args) => {
      await gate2;
      return original2(...args);
    });
    p.host.onOpen = (s) => s.sendBearer("user-token-abcd");
    const run2 = p.auth.signIn();
    await vi.advanceTimersByTimeAsync(10);
    await p.auth.savePastedToken("pasted-token-1234");
    release2();
    await run2;
    expect(p.store.value?.token).toBe("pasted-token-1234");
  });
});

describe("engine pushes and sign-in calls", () => {
  it("sends what the store holds when the push goes out, one push at a time", async () => {
    const t = setup();
    const slow: Array<() => void> = [];
    t.engine.setSession = vi.fn((token: string | null) => {
      t.engine.session.push(token);
      return new Promise<void>((resolve) => slow.push(resolve));
    }) as never;
    const first = t.auth.savePastedToken("pasted-token-1111");
    const second = t.auth.signOut();
    await vi.advanceTimersByTimeAsync(10);
    // Signed out before the first push left: it carries the store's state, not the paste.
    expect(t.engine.session).toEqual([null]);
    expect(slow).toHaveLength(1);
    slow.shift()!();
    await vi.advanceTimersByTimeAsync(10);
    expect(t.engine.session).toEqual([null, null]);
    slow.shift()!();
    await Promise.all([first, second]);
  });

  it("joins the renewal that is running instead of opening a second window", async () => {
    const t = setup({ "first-token-aaaa": user(T0 + HOUR) });
    t.host.onOpen = (s) => s.sendBearer("first-token-aaaa");
    await t.auth.signIn();
    t.host.opened.length = 0;
    t.host.onOpen = () => undefined;
    const renewing = t.auth.refreshNow();
    const joined = t.auth.signIn();
    await vi.advanceTimersByTimeAsync(REFRESH_WAIT_MS + 10);
    await Promise.all([renewing, joined]);
    // The direct read found nothing, so the one fallback window was the only window.
    expect(t.host.opened).toHaveLength(1);
    expect(t.host.opened[0]!.visible).toBe(false);
  });

  it("dispose closes a hidden renewal window", async () => {
    const t = setup({ "first-token-aaaa": user(T0 + HOUR) });
    t.host.onOpen = (s) => s.sendBearer("first-token-aaaa");
    await t.auth.signIn();
    t.host.opened.length = 0;
    t.host.onOpen = () => undefined;
    void t.auth.refreshNow();
    await vi.advanceTimersByTimeAsync(10);
    t.auth.dispose();
    expect(t.host.opened[0]!.surface.closed).toBe(true);
  });

  it("tries the migration again at the next start when it failed", async () => {
    const t = setup();
    let fail = true;
    t.engine.takeLegacy = async () => {
      if (fail) throw new Error("engine down");
      return { token: "legacy-token-7777" };
    };
    await t.auth.onEngineStarted();
    fail = false;
    await t.auth.onEngineStarted();
    expect(t.store.value?.token).toBe("legacy-token-7777");
  });
});

/** The website's session JSON as measured on a live sign-in (2026-10-12, Windows). */
function sessionJson(token: string, endsAt: number, extra: Record<string, unknown> = {}) {
  return {
    user: { email: "anna@example.com" },
    expires: new Date(T0 + 30 * 24 * HOUR).toISOString(),
    token: {
      accessToken: token,
      expiresIn: 600,
      tokenType: "Bearer",
      scope: "app:prostore user:dj",
      anon: false,
      accessTokenExpires: endsAt,
      ...extra,
    },
    introspect: { application_id: 1, user_id: 77, username: "anna", scope: "app:prostore user:dj", feature: [] },
  };
}
const MIN = 60_000;

describe("signing in, with the session endpoint", () => {
  it("learns the expiry with a session read right after a header capture", async () => {
    const t = setup({ "hdr-token-aaaa": { body: { active: true, username: "anna", exp: null } } });
    t.host.onOpen = (surface) => surface.sendBearer("hdr-token-aaaa");
    t.host.session = sessionJson("hdr-token-aaaa", T0 + 12 * MIN);
    const status = await t.auth.signIn();
    expect(t.host.sessionReads).toBe(1);
    expect(t.store.value?.expires_at).toBe(new Date(T0 + 12 * MIN).toISOString());
    expect(status.expires_at).toBe(new Date(T0 + 12 * MIN).toISOString());
  });

  it("prefers the session's token when it differs from the header's", async () => {
    const t = setup({
      "hdr-token-aaaa": { body: { active: true, username: "anna", exp: null } },
      "ses-token-bbbb": { body: { active: true, username: "anna", exp: null } },
    });
    t.host.onOpen = (surface) => surface.sendBearer("hdr-token-aaaa");
    t.host.session = sessionJson("ses-token-bbbb", T0 + 12 * MIN);
    await t.auth.signIn();
    expect(t.store.value).toEqual({
      token: "ses-token-bbbb",
      expires_at: new Date(T0 + 12 * MIN).toISOString(),
      source: "signin",
    });
  });

  it("ignores the anonymous token the session also holds", async () => {
    const t = setup({ "anon-token-0000": { body: { active: true, username: "x", scope: "app:prostore user:anon" } } });
    t.host.onOpen = (surface) => {
      surface.session = sessionJson("anon-token-0000", T0 + 12 * MIN, { anon: true });
    };
    void t.auth.signIn();
    await vi.advanceTimersByTimeAsync(SESSION_POLL_MS * 3);
    expect(t.introspected).toEqual([]);
    expect(t.store.value).toBeNull();
  });
});

describe("the session's own user scope, when introspection cannot decide", () => {
  const forbidden = { status: 403, raw: "<html>forbidden</html>", contentType: "text/html" };

  it("regression: C20 signs in on the session's user scope when every introspection is a 403", async () => {
    const t = setup({ "ses-token-aaaa": forbidden, "ses-token-bbbb": forbidden });
    t.host.onOpen = (surface) => {
      surface.session = sessionJson("ses-token-aaaa", T0 + 12 * MIN);
    };
    const run = t.auth.signIn();
    await vi.advanceTimersByTimeAsync(SESSION_POLL_MS + 10);
    const status = await run;
    expect(status.state).toBe("signed_in");
    expect(t.host.opened[0]!.surface.closed).toBe(true);
    expect(t.store.value).toEqual({
      token: "ses-token-aaaa",
      expires_at: new Date(T0 + 12 * MIN).toISOString(),
      source: "signin",
    });
    expect(t.engine.session).toEqual(["ses-token-aaaa"]);
    // Renewal is on the calendar, as for any sign-in: a minute before the end.
    t.host.opened.length = 0;
    t.host.session = sessionJson("ses-token-bbbb", T0 + 24 * MIN);
    t.engine.session.length = 0;
    await vi.advanceTimersByTimeAsync(11 * MIN + 5000);
    expect(t.store.value?.token).toBe("ses-token-bbbb");
    expect(t.engine.session).toEqual(["ses-token-bbbb"]);
    expect(t.host.opened).toHaveLength(0);
  });

  it("regression: C20 renews on the session's user scope while introspection still answers 403", async () => {
    const t = setup({ "first-token-aaaa": forbidden, "second-token-bbbb": forbidden, "third-token-cccc": forbidden });
    t.host.onOpen = (surface) => {
      surface.session = sessionJson("first-token-aaaa", T0 + 10 * MIN);
    };
    const run = t.auth.signIn();
    await vi.advanceTimersByTimeAsync(SESSION_POLL_MS + 10);
    await run;
    t.host.opened.length = 0;
    t.host.onOpen = () => undefined;
    t.host.session = (n: number) => (n <= 1 ? sessionJson("second-token-bbbb", T0 + 22 * MIN) : sessionJson("third-token-cccc", T0 + 34 * MIN));
    t.host.sessionReads = 0;
    await vi.advanceTimersByTimeAsync(9 * MIN + 1000);
    expect(t.store.value?.token).toBe("second-token-bbbb");
    await vi.advanceTimersByTimeAsync(12 * MIN);
    expect(t.store.value?.token).toBe("third-token-cccc");
    expect(t.store.value?.source).toBe("signin");
    expect(t.auth.status().state).toBe("signed_in");
  });

  it("also trusts it when the answer is not JSON or the network fails", async () => {
    const t = setup({ "ses-token-aaaa": { raw: "<html>challenge</html>", contentType: "text/html" } });
    t.host.onOpen = (surface) => {
      surface.session = sessionJson("ses-token-aaaa", T0 + 12 * MIN);
    };
    const run = t.auth.signIn();
    await vi.advanceTimersByTimeAsync(SESSION_POLL_MS + 10);
    expect((await run).state).toBe("signed_in");

    const u = setup();
    u.fetchImpl.mockImplementation(async () => {
      throw new Error("offline");
    });
    u.host.onOpen = (surface) => {
      surface.session = sessionJson("ses-token-aaaa", T0 + 12 * MIN);
    };
    const run2 = u.auth.signIn();
    await vi.advanceTimersByTimeAsync(SESSION_POLL_MS + 10);
    expect((await run2).state).toBe("signed_in");
  });

  it("never overrides a definite no: introspection 401, inactive or anon wins over the session", async () => {
    for (const answer of [
      { status: 401 },
      { body: { active: false, scope: "app:prostore user:dj", username: "anna" } },
      { body: { active: true, scope: "app:prostore user:anon", username: "x" } },
    ]) {
      const t = setup({ "ses-token-aaaa": answer });
      t.host.onOpen = (surface) => {
        surface.session = sessionJson("ses-token-aaaa", T0 + 12 * MIN);
      };
      void t.auth.signIn();
      await vi.advanceTimersByTimeAsync(SESSION_POLL_MS * 5);
      expect(t.store.value).toBeNull();
      expect(t.engine.session).toEqual([]);
      expect(t.host.opened[0]!.surface.closed).toBe(false);
    }
  });

  it("never trusts a header token the session does not name", async () => {
    const t = setup({ "hdr-token-aaaa": forbidden, "other-token-bbbb": forbidden });
    t.host.onOpen = (surface) => {
      surface.sendBearer("hdr-token-aaaa");
      surface.session = sessionJson("other-token-bbbb", T0 + 12 * MIN);
    };
    void t.auth.signIn();
    await vi.advanceTimersByTimeAsync(SESSION_POLL_MS * 5);
    expect(t.store.value?.token).not.toBe("hdr-token-aaaa");
    expect(t.store.value?.token).toBe("other-token-bbbb");
  });

  it("never trusts a header-only token when the session has no user scope", async () => {
    const t = setup({ "hdr-token-aaaa": forbidden });
    t.host.onOpen = (surface) => surface.sendBearer("hdr-token-aaaa");
    void t.auth.signIn();
    await vi.advanceTimersByTimeAsync(SESSION_POLL_MS * 5);
    expect(t.store.value).toBeNull();
  });

  it("never trusts an anonymous session token", async () => {
    const t = setup({ "anon-token-0000": forbidden });
    t.host.onOpen = (surface) => {
      surface.session = sessionJson("anon-token-0000", T0 + 12 * MIN, { anon: true, scope: "app:prostore user:anon" });
    };
    void t.auth.signIn();
    await vi.advanceTimersByTimeAsync(SESSION_POLL_MS * 5);
    expect(t.store.value).toBeNull();
  });
});

describe("when the sign-in window closes", () => {
  it("regression: C20 reads the session once more and signs in when the page finished just before the close", async () => {
    const t = setup({ "user-token-abcd": user(T0 + 10 * MIN) });
    t.host.onOpen = (surface) => {
      // The page signs in 100 ms in; the person (or the app) closes the window before the next poll.
      setTimeout(() => {
        t.host.session = sessionJson("user-token-abcd", T0 + 10 * MIN);
        surface.close();
      }, 100);
    };
    const run = t.auth.signIn();
    await vi.advanceTimersByTimeAsync(200);
    const status = await run;
    expect(status.state).toBe("signed_in");
    expect(t.store.value?.token).toBe("user-token-abcd");
    expect(t.store.value?.source).toBe("signin");
    expect(t.engine.session).toEqual(["user-token-abcd"]);
  });

  it("regression: C20 the final read takes the session's scope when introspection cannot decide", async () => {
    const t = setup({ "user-token-abcd": { status: 403, raw: "<html>no</html>" } });
    t.host.onOpen = (surface) => {
      setTimeout(() => {
        t.host.session = sessionJson("user-token-abcd", T0 + 10 * MIN);
        surface.close();
      }, 100);
    };
    const run = t.auth.signIn();
    await vi.advanceTimersByTimeAsync(200);
    expect((await run).state).toBe("signed_in");
  });

  it("regression: C20 a definite no during the window is not overridden by the final read (anon, then 403 + user scope)", async () => {
    const t = setup({
      "user-token-abcd": (askedBefore) =>
        askedBefore === 0 ? { body: { active: true, scope: "app:prostore user:anon", username: "x" } } : { status: 403, raw: "<html>no</html>" },
    });
    t.host.onOpen = (surface) => {
      setTimeout(() => surface.sendBearer("user-token-abcd"), 50);
      setTimeout(() => {
        t.host.session = sessionJson("user-token-abcd", T0 + 10 * MIN);
        surface.close();
      }, 100);
    };
    const run = t.auth.signIn();
    await vi.advanceTimersByTimeAsync(200);
    expect((await run).state).toBe("signed_out");
    expect(t.store.value).toBeNull();
    expect(t.introspected).toEqual(["user-token-abcd"]);
  });

  it("regression: C20 a 401 during the window is not overridden by the final read either", async () => {
    const t = setup({
      "user-token-abcd": (askedBefore) => (askedBefore === 0 ? { status: 401 } : { status: 403, raw: "<html>no</html>" }),
    });
    t.host.onOpen = (surface) => {
      setTimeout(() => surface.sendBearer("user-token-abcd"), 50);
      setTimeout(() => {
        t.host.session = sessionJson("user-token-abcd", T0 + 10 * MIN);
        surface.close();
      }, 100);
    };
    const run = t.auth.signIn();
    await vi.advanceTimersByTimeAsync(200);
    expect((await run).state).toBe("signed_out");
    expect(t.store.value).toBeNull();
  });

  it("leaves no backoff timer behind once the window has closed", async () => {
    // 403 forever: a backoff timer is waiting when the window closes, and it must be cleared.
    const t = setup({ "user-token-abcd": { status: 403, raw: "<html>no</html>" } });
    t.host.onOpen = (surface) => {
      setTimeout(() => surface.sendBearer("user-token-abcd"), 10);
    };
    const run = t.auth.signIn();
    await vi.advanceTimersByTimeAsync(10);
    expect(vi.getTimerCount()).toBeGreaterThan(0);
    const before = t.host.opened[0]!.surface;
    before.close();
    await vi.advanceTimersByTimeAsync(0);
    await run;
    // Closed: the capture's timers (poll, backoff) are all gone.
    expect(vi.getTimerCount()).toBe(0);
  });

  it("stays signed out, and keeps a waiting renewal, when the final read finds nothing", async () => {
    const t = setup();
    t.store.value = { token: "kept-token-1111", expires_at: new Date(T0 + 10 * MIN).toISOString(), source: "signin" };
    t.host.session = {};
    t.host.onOpen = (surface) => queueMicrotask(() => surface.close());
    const status = await t.auth.signIn();
    expect(t.host.sessionReads).toBe(1);
    expect(t.store.saves).toBe(0);
    expect(status.state).toBe("signed_in");
    // The stored token's renewal is still on the calendar.
    t.host.session = sessionJson("kept-token-1111", T0 + 22 * MIN);
    await vi.advanceTimersByTimeAsync(10 * MIN);
    expect(t.host.sessionReads).toBeGreaterThan(1);
  });

  it("is signed out after a close with an empty session", async () => {
    const t = setup();
    t.host.session = {};
    t.host.onOpen = (surface) => queueMicrotask(() => surface.close());
    expect((await t.auth.signIn()).state).toBe("signed_out");
    expect(t.store.value).toBeNull();
  });

  it("does not take a guest token the session still holds at the close", async () => {
    const t = setup({ "anon-token-0000": { body: { active: true, scope: "app:prostore user:anon", username: "x" } } });
    t.host.session = sessionJson("anon-token-0000", T0 + 10 * MIN, { anon: true, scope: "app:prostore user:anon" });
    t.host.onOpen = (surface) => queueMicrotask(() => surface.close());
    expect((await t.auth.signIn()).state).toBe("signed_out");
    expect(t.store.value).toBeNull();
  });

  it("stores nothing when a sign-out comes during the final read", async () => {
    const t = setup({ "user-token-abcd": user(T0 + 10 * MIN) });
    let release: (value: unknown) => void = () => undefined;
    t.host.fetchSessionJson = () => new Promise((resolve) => (release = resolve));
    t.host.onOpen = (surface) => queueMicrotask(() => surface.close());
    const run = t.auth.signIn();
    await vi.advanceTimersByTimeAsync(10);
    const out = t.auth.signOut();
    release(sessionJson("user-token-abcd", T0 + 10 * MIN));
    await out;
    const status = await run;
    expect(status.state).toBe("signed_out");
    expect(t.store.value).toBeNull();
    expect(t.engine.session.at(-1)).toBeNull();
  });

  it("does not do a final read when the window was closed by a sign-out", async () => {
    const t = setup();
    t.host.session = {};
    t.host.onOpen = () => undefined;
    const run = t.auth.signIn();
    await vi.advanceTimersByTimeAsync(10);
    await t.auth.signOut();
    await run;
    expect(t.host.sessionReads).toBe(0);
  });
});

describe("the sign-in log", () => {
  /** A real log over an in-memory folder, so what the formatter lets through is what is checked. */
  function memoryLog() {
    const files = new Map<string, string>();
    const fs: SignInLogFs = {
      mkdir: async () => undefined,
      appendFile: async (file, text) => void files.set(file, (files.get(file) ?? "") + text),
      stat: async (file) => ({ size: Buffer.byteLength(files.get(file) ?? "") }),
      rename: async () => undefined,
      rm: async () => undefined,
    };
    const log = new BeatportSignInLog({ getLogsDir: async () => "/logs", fallbackDir: () => "/x", fs, now: () => Date.now() });
    return {
      send: (event: string, fields?: Record<string, string | number | boolean | null | undefined>) => log.log(event, fields),
      text: async () => {
        await vi.advanceTimersByTimeAsync(0);
        await log.flush();
        return [...files.values()].join("");
      },
    };
  }

  const person = { username: "dj@example.com", user_id: 12345, client_id: "SECRET-MARKER-client" };

  it("regression: C20 records the flows (bearer, 403 + session scope, HTML, final read, renewal, sign-out, paste) with no secret in them", async () => {
    const lines = memoryLog();
    const forbidden = { status: 403, raw: "<html>SECRET-MARKER-body Bearer eyJabc code=1</html>", contentType: "text/html" };
    const t = setup(
      {
        "SECRET-MARKER-header-1": { body: { scope: "app:prostore user:dj", exp: null, ...person } },
        "eyJSECRET-MARKER-jwt-2": forbidden,
        "SECRET-MARKER-html-3": { raw: "<html>challenge</html>", contentType: "text/html; charset=utf-8" },
        "SECRET-MARKER-final-4": { status: 503, raw: "SECRET-MARKER" },
        "SECRET-MARKER-renewed-5": forbidden,
      },
      { log: lines.send },
    );

    // 1. a bearer introspection that names a user
    t.host.onOpen = (surface) => surface.sendBearer("SECRET-MARKER-header-1");
    await t.auth.signIn();
    await t.auth.signOut();

    // 2. the session's scope, with introspection 403 on a JWT-looking token
    t.host.onOpen = (surface) => {
      surface.sendBearer("eyJSECRET-MARKER-jwt-2");
      surface.session = sessionJson("eyJSECRET-MARKER-jwt-2", T0 + 12 * MIN);
    };
    const second = t.auth.signIn();
    await vi.advanceTimersByTimeAsync(SESSION_POLL_MS + 10);
    await second;

    // 3. renewal by the session's scope
    t.host.session = sessionJson("SECRET-MARKER-renewed-5", T0 + 30 * MIN);
    await vi.advanceTimersByTimeAsync(12 * MIN);
    await t.auth.signOut();

    // 4. an HTML answer, backing off
    t.host.onOpen = (surface) => surface.sendBearer("SECRET-MARKER-html-3");
    void t.auth.signIn();
    await vi.advanceTimersByTimeAsync(30_000);
    await t.auth.signOut();

    // 5. the final read at the close
    t.host.session = null;
    t.fetchImpl.mockImplementation(async () => new Response("SECRET-MARKER", { status: 503 }));
    t.host.onOpen = (surface) =>
      setTimeout(() => {
        t.host.session = sessionJson("SECRET-MARKER-final-4", T0 + 60 * MIN);
        surface.close();
      }, 100);
    const last = t.auth.signIn();
    await vi.advanceTimersByTimeAsync(200);
    await last;

    // 6. a paste
    await t.auth.savePastedToken("SECRET-MARKER-pasted-6");
    await t.auth.savePastedToken("");

    const text = await lines.text();
    for (const event of ["bearer seen", "introspect", "accepted", "backoff", "renew", "final read", "signout", "pasted", "capture ended"]) {
      expect(text, event).toContain(`  ${event}  `.trimEnd());
    }
    expect(text).toContain("via=session-scope");
    expect(text).toContain("via=final-read");
    expect(text).toMatch(/accepted  via=final-read source=session-scope n=\d+ /);
    expect(text).toContain("jwt=yes");
    expect(text).toContain("store=file");
    expect(text).toContain("engine=ok");
    expect(text).toContain("scope=app:prostore user:dj");
    expect(text).toContain("username=yes");
    expect(text).not.toMatch(/SECRET-MARKER|eyJ|Bearer|code=|@|example|12345|anna|dj-|challenge/);
    for (const line of text.split("\n").filter((line) => line !== "")) expect(line.length).toBeLessThanOrEqual(200);
  });

  it("says which store kept the token and whether the engine was told", async () => {
    const lines = memoryLog();
    const t = setup({ "user-token-abcd": user(T0 + HOUR) }, { log: lines.send });
    t.store.secure = false;
    t.engine.setSession = async () => {
      throw new Error("engine down");
    };
    t.host.onOpen = (surface) => surface.sendBearer("user-token-abcd");
    await t.auth.signIn();
    const text = await lines.text();
    expect(text).toContain("store=memory");
    expect(text).toContain("engine=failed");
    expect(text).toMatch(/accepted  via=introspect n=1 expires_in_s=3600 /);
  });

  it("logs a failing renewal with its backoff", async () => {
    const lines = memoryLog();
    const t = setup({ "first-token-aaaa": user(T0 + 10 * MIN) }, { log: lines.send });
    t.host.onOpen = (surface) => surface.sendBearer("first-token-aaaa");
    t.host.session = sessionJson("first-token-aaaa", T0 + 10 * MIN);
    await t.auth.signIn();
    t.host.onOpen = () => undefined;
    t.host.session = null;
    await vi.advanceTimersByTimeAsync(9 * MIN + 1000 + REFRESH_WAIT_MS + 100);
    expect(await lines.text()).toContain("renew  outcome=failed backoff_s=60");
  });

  it("does not let a log that throws break the sign-in", async () => {
    const t = setup({ "user-token-abcd": user(T0 + HOUR) }, {
      log: () => {
        throw new Error("log broke");
      },
    });
    t.host.onOpen = (surface) => surface.sendBearer("user-token-abcd");
    expect((await t.auth.signIn()).state).toBe("signed_in");
  });
});

describe("renewing", () => {
  async function signedIn() {
    const t = setup({
      "first-token-aaaa": user(T0 + 10 * MIN),
      "second-token-bbbb": { body: { active: true, username: "anna", exp: null } },
      "third-token-cccc": { body: { active: true, username: "anna", exp: null } },
    });
    t.host.onOpen = (surface) => surface.sendBearer("first-token-aaaa");
    t.host.session = sessionJson("first-token-aaaa", T0 + 10 * MIN);
    await t.auth.signIn();
    t.host.opened.length = 0;
    t.host.onOpen = () => undefined;
    return t;
  }

  it("reads the session endpoint a minute before the end and rotates tokens with no window", async () => {
    const t = await signedIn();
    const end2 = T0 + 22 * MIN;
    const end3 = T0 + 34 * MIN;
    t.host.session = (n: number) =>
      n <= 1 ? sessionJson("second-token-bbbb", end2) : sessionJson("third-token-cccc", end3);
    t.host.sessionReads = 0;
    t.engine.session.length = 0;

    await vi.advanceTimersByTimeAsync(9 * MIN - 1000);
    expect(t.host.sessionReads).toBe(0);
    await vi.advanceTimersByTimeAsync(2000);
    expect(t.store.value?.token).toBe("second-token-bbbb");
    expect(t.store.value?.expires_at).toBe(new Date(end2).toISOString());
    expect(t.engine.session).toEqual(["second-token-bbbb"]);

    await vi.advanceTimersByTimeAsync(12 * MIN);
    expect(t.store.value?.token).toBe("third-token-cccc");
    expect(t.engine.session).toEqual(["second-token-bbbb", "third-token-cccc"]);
    expect(t.auth.status().state).toBe("signed_in");
    expect(t.host.opened).toHaveLength(0);
    expect(t.broadcasts.at(-1)!.expires_at).toBe(new Date(end3).toISOString());
  });

  it("hands the engine the stored token's end with the token", async () => {
    const t = await signedIn();
    expect(t.engine.session.at(-1)).toBe("first-token-aaaa");
    expect(t.engine.expiries.at(-1)).toBe(new Date(T0 + 10 * MIN).toISOString());
  });

  it("when the same token comes back, looks at end+0.5s and then every second until renewed", async () => {
    const t = await signedIn();
    let reads = 0;
    t.host.session = (n: number) => {
      reads = n;
      return n <= 4 ? sessionJson("first-token-aaaa", T0 + 10 * MIN) : sessionJson("second-token-bbbb", T0 + 22 * MIN);
    };
    t.host.sessionReads = 0;
    await vi.advanceTimersByTimeAsync(9 * MIN + 1000); // read 1, a minute early: same
    expect(reads).toBe(1);
    await vi.advanceTimersByTimeAsync(MIN - 1000 + SAME_TOKEN_GRACE_MS - 100); // just before end+0.5s
    expect(reads).toBe(1);
    await vi.advanceTimersByTimeAsync(200);
    expect(reads).toBe(2);
    await vi.advanceTimersByTimeAsync(1000);
    expect(reads).toBe(3);
    await vi.advanceTimersByTimeAsync(1000);
    expect(reads).toBe(4);
    await vi.advanceTimersByTimeAsync(1000);
    expect(reads).toBe(5);
    expect(t.store.value?.token).toBe("second-token-bbbb");
    expect(t.engine.session.at(-1)).toBe("second-token-bbbb");
    expect(t.engine.expiries.at(-1)).toBe(new Date(T0 + 22 * MIN).toISOString());
    expect(t.host.opened).toHaveLength(0);
  });

  it("pushes a later end to the engine when the same token comes back with it", async () => {
    const t = await signedIn();
    t.host.session = sessionJson("first-token-aaaa", T0 + 11 * MIN);
    t.host.sessionReads = 0;
    const before = t.engine.session.length;
    await vi.advanceTimersByTimeAsync(9 * MIN + 1000);
    expect(t.engine.session.length).toBe(before + 1);
    expect(t.engine.session.at(-1)).toBe("first-token-aaaa");
    expect(t.engine.expiries.at(-1)).toBe(new Date(T0 + 11 * MIN).toISOString());
  });

  it("logs the first and the last of a run of same-token answers, not every poll", async () => {
    const logged: Array<[string, Record<string, unknown> | undefined]> = [];
    const t = setup(
      { "first-token-aaaa": user(T0 + 10 * MIN), "second-token-bbbb": user(T0 + 22 * MIN) },
      { log: (event, fields) => void logged.push([event, fields as Record<string, unknown> | undefined]) },
    );
    t.host.onOpen = (surface) => surface.sendBearer("first-token-aaaa");
    t.host.session = sessionJson("first-token-aaaa", T0 + 10 * MIN);
    await t.auth.signIn();
    t.host.session = (n: number) =>
      n <= 6 ? sessionJson("first-token-aaaa", T0 + 10 * MIN) : sessionJson("second-token-bbbb", T0 + 22 * MIN);
    t.host.sessionReads = 0;
    await vi.advanceTimersByTimeAsync(10 * MIN + 10_000);
    const same = logged.filter(([e, f]) => e === "renew" && f?.outcome === "same");
    expect(same).toHaveLength(2);
    expect(same[1]![1]?.last).toBe(true);
  });

  it("takes seconds for accessTokenExpires as well as milliseconds", async () => {
    const t = await signedIn();
    t.host.session = sessionJson("second-token-bbbb", Math.floor((T0 + 22 * MIN) / 1000));
    await vi.advanceTimersByTimeAsync(10 * MIN);
    expect(t.store.value?.expires_at).toBe(new Date(T0 + 22 * MIN).toISOString());
  });

  it("looks again just after the end when the same token comes back", async () => {
    const t = await signedIn();
    t.host.session = (n: number) =>
      n === 1 ? sessionJson("first-token-aaaa", T0 + 10 * MIN) : sessionJson("second-token-bbbb", T0 + 22 * MIN);
    t.host.sessionReads = 0;
    await vi.advanceTimersByTimeAsync(9 * MIN + 1000);
    expect(t.host.sessionReads).toBe(1);
    expect(t.store.value?.token).toBe("first-token-aaaa");
    expect(t.auth.status().state).toBe("signed_in");

    await vi.advanceTimersByTimeAsync(MIN + SAME_TOKEN_GRACE_MS - 2000);
    expect(t.host.sessionReads).toBe(1);
    await vi.advanceTimersByTimeAsync(3000);
    expect(t.host.sessionReads).toBe(2);
    expect(t.store.value?.token).toBe("second-token-bbbb");
    expect(t.host.opened).toHaveLength(0);
  });

  it("retries with backoff, tries one hidden window, and is expired only after the end", async () => {
    const t = await signedIn();
    t.host.session = null;
    t.host.sessionReads = 0;

    // First read, a minute before the end: fails, one hidden window finds nothing, still signed in.
    await vi.advanceTimersByTimeAsync(9 * MIN + 1000);
    expect(t.host.sessionReads).toBe(1);
    await vi.advanceTimersByTimeAsync(REFRESH_WAIT_MS);
    expect(t.host.opened).toHaveLength(1);
    expect(t.host.opened[0]!.visible).toBe(false);
    expect(t.host.opened[0]!.surface.closed).toBe(true);
    expect(t.auth.status().state).toBe("signed_in");

    // Retry after 1 minute (end is 1 minute away at best; the token is now at its end).
    await vi.advanceTimersByTimeAsync(RENEW_BACKOFF_MS[0]!);
    expect(t.host.sessionReads).toBe(2);
    expect(t.auth.status().state).toBe("expired");
    expect(t.broadcasts.at(-1)!.state).toBe("expired");
    // The fallback window is not opened again.
    expect(t.host.opened).toHaveLength(1);

    // Then 5 minutes, then 15 minutes, and 15 minutes after that.
    const reads = t.host.sessionReads;
    await vi.advanceTimersByTimeAsync(RENEW_BACKOFF_MS[1]!);
    expect(t.host.sessionReads).toBe(reads + 1);
    await vi.advanceTimersByTimeAsync(RENEW_BACKOFF_MS[2]!);
    expect(t.host.sessionReads).toBe(reads + 2);
    await vi.advanceTimersByTimeAsync(RENEW_BACKOFF_MS[2]!);
    expect(t.host.sessionReads).toBe(reads + 3);
    expect(t.host.opened).toHaveLength(1);
  });

  it("while offline after a failed renewal, looks for the network every 15 s and renews at once when it is back (N5)", async () => {
    let online = false;
    const t = setup(
      {
        "first-token-aaaa": user(T0 + 10 * MIN),
        "second-token-bbbb": { body: { active: true, username: "anna", exp: null } },
      },
      { isOnline: () => online },
    );
    t.host.onOpen = (surface) => surface.sendBearer("first-token-aaaa");
    t.host.session = sessionJson("first-token-aaaa", T0 + 10 * MIN);
    await t.auth.signIn();
    t.host.opened.length = 0;
    t.host.onOpen = () => undefined;
    t.host.session = new Error("offline");
    t.host.sessionReads = 0;

    // The first read fails, one hidden window finds nothing, and the token then ends offline.
    await vi.advanceTimersByTimeAsync(10 * MIN + REFRESH_WAIT_MS + 5000);
    expect(t.auth.status().state).toBe("expired");
    const readsOffline = t.host.sessionReads;

    // Offline: cheap looks, and no more reads than the usual 1/5/15-minute steps.
    await vi.advanceTimersByTimeAsync(20 * MIN);
    expect(t.host.sessionReads - readsOffline).toBeLessThanOrEqual(3);

    // The network returns: the next look renews at once, not up to 15 minutes later.
    online = true;
    t.host.session = sessionJson("second-token-bbbb", T0 + 60 * MIN);
    await vi.advanceTimersByTimeAsync(OFFLINE_POLL_MS + 1000);
    expect(t.store.value?.token).toBe("second-token-bbbb");
    expect(t.auth.status().state).toBe("signed_in");
  });

  it("still retries at the usual steps when the computer wrongly says it is offline (N5 review)", async () => {
    const t = setup(
      {
        "first-token-aaaa": user(T0 + 10 * MIN),
        "second-token-bbbb": { body: { active: true, username: "anna", exp: null } },
      },
      { isOnline: () => false },
    );
    t.host.onOpen = (surface) => surface.sendBearer("first-token-aaaa");
    t.host.session = sessionJson("first-token-aaaa", T0 + 10 * MIN);
    await t.auth.signIn();
    t.host.onOpen = () => undefined;
    t.host.session = new Error("offline");
    await vi.advanceTimersByTimeAsync(10 * MIN + REFRESH_WAIT_MS + 5000);
    expect(t.auth.status().state).toBe("expired");

    t.host.session = sessionJson("second-token-bbbb", T0 + 90 * MIN);
    await vi.advanceTimersByTimeAsync(RENEW_BACKOFF_MS[2]! + OFFLINE_POLL_MS);
    expect(t.store.value?.token).toBe("second-token-bbbb");
    expect(t.auth.status().state).toBe("signed_in");
  });

  it("recovers from expired when the endpoint serves a new token again", async () => {
    const t = await signedIn();
    t.host.session = new Error("offline");
    await vi.advanceTimersByTimeAsync(30 * MIN);
    expect(t.auth.status().state).toBe("expired");
    t.host.session = sessionJson("second-token-bbbb", T0 + 120 * MIN);
    await vi.advanceTimersByTimeAsync(15 * MIN);
    expect(t.store.value?.token).toBe("second-token-bbbb");
    expect(t.auth.status().state).toBe("signed_in");
  });

  it("uses the hidden window once when the direct read fails, and takes the token it yields with its end", async () => {
    const t = await signedIn();
    const end2 = T0 + 25 * MIN;
    // The direct read fails; the read after the fallback's header capture finds the session again.
    t.host.session = (n: number) => (n <= 1 ? null : sessionJson("second-token-bbbb", end2));
    t.host.sessionReads = 0;
    t.host.onOpen = (surface) => surface.sendBearer("second-token-bbbb");
    await vi.advanceTimersByTimeAsync(10 * MIN);
    expect(t.host.opened).toHaveLength(1);
    expect(t.host.opened[0]!.visible).toBe(false);
    expect(t.store.value?.token).toBe("second-token-bbbb");
    expect(t.store.value?.expires_at).toBe(new Date(end2).toISOString());
    expect(t.auth.status().state).toBe("signed_in");
  });

  describe("a hidden renewal when the session read is refused (HTML 403)", () => {
    const anon = { body: { active: true, scope: "app:prostore user:anon", username: "", user_id: "" } };

    async function renewing() {
      const t = setup({
        "first-token-aaaa": user(T0 + 10 * MIN),
        "anon-token-0000": anon,
        "second-token-bbbb": { body: { active: true, username: "anna", exp: null } },
      });
      t.host.onOpen = (surface) => surface.sendBearer("first-token-aaaa");
      t.host.session = sessionJson("first-token-aaaa", T0 + 10 * MIN);
      await t.auth.signIn();
      t.host.opened.length = 0;
      t.host.session = null; // the direct read finds nothing usable
      t.host.sessionReads = 0;
      return t;
    }

    it("checks the user token that follows an anonymous one in the same hidden window", async () => {
      const t = await renewing();
      // The window loads at the renewal time, a minute before the stored token ends; the page
      // sends an anon token and then a new user token.
      t.host.onOpen = (surface, visible) => {
        expect(visible).toBe(false);
        surface.sendBearer("anon-token-0000");
        setTimeout(() => surface.sendBearer("second-token-bbbb"), 2000);
      };
      await vi.advanceTimersByTimeAsync(10 * MIN + 5000);
      expect(t.introspected).toContain("anon-token-0000");
      expect(t.introspected).toContain("second-token-bbbb");
      expect(t.store.value?.token).toBe("second-token-bbbb");
      expect(t.auth.status().state).toBe("signed_in");
    });

    it("does not give up when the page sends the stored token, still valid, after an anonymous one", async () => {
      const t = await renewing();
      t.host.onOpen = (surface) => {
        surface.sendBearer("anon-token-0000");
        setTimeout(() => surface.sendBearer("first-token-aaaa"), 2000);
      };
      await vi.advanceTimersByTimeAsync(9 * MIN + 1000 + REFRESH_WAIT_MS + 1000);
      expect(t.host.opened).toHaveLength(1);
      expect(t.host.opened[0]!.surface.closed).toBe(true);
      // Not a failed renewal: the token is kept and the next look is just after its end.
      expect(t.store.value?.token).toBe("first-token-aaaa");
      expect(t.auth.status().state).toBe("signed_in");
      t.host.onOpen = (surface) => {
        surface.sendBearer("anon-token-0000");
        setTimeout(() => surface.sendBearer("second-token-bbbb"), 2000);
      };
      await vi.advanceTimersByTimeAsync(MIN + SAME_TOKEN_GRACE_MS + 10_000);
      expect(t.host.opened).toHaveLength(2);
      expect(t.store.value?.token).toBe("second-token-bbbb");
      expect(t.auth.status().state).toBe("signed_in");
    });
  });

  describe("a hidden renewal, further cases", () => {
    async function renewing() {
      const t = setup({
        "first-token-aaaa": user(T0 + 10 * MIN),
        "second-token-bbbb": { body: { active: true, username: "anna", exp: null } },
      });
      t.host.onOpen = (surface) => surface.sendBearer("first-token-aaaa");
      t.host.session = sessionJson("first-token-aaaa", T0 + 10 * MIN);
      await t.auth.signIn();
      t.host.opened.length = 0;
      t.host.session = null;
      t.host.sessionReads = 0;
      return t;
    }

    it("tries a window at every backoff step once windows have worked: unchanged at end+3s, rotated at the next try", async () => {
      const t = await renewing();
      // The window sees the stored token (unchanged) at the first and the second try.
      t.host.onOpen = (surface) => surface.sendBearer("first-token-aaaa");
      await vi.advanceTimersByTimeAsync(9 * MIN + 1000 + REFRESH_WAIT_MS + 1000);
      expect(t.host.opened).toHaveLength(1);
      expect(t.store.value?.token).toBe("first-token-aaaa");
      // Just after the end: the site has not rotated yet, so this window ends with nothing new.
      t.host.onOpen = () => undefined;
      await vi.advanceTimersByTimeAsync(MIN + SAME_TOKEN_GRACE_MS + REFRESH_WAIT_MS + 1000);
      expect(t.host.opened).toHaveLength(2);
      expect(t.store.value?.token).toBe("first-token-aaaa");
      // The next backoff try opens a window again, and the site has rotated.
      t.host.onOpen = (surface) => surface.sendBearer("second-token-bbbb");
      await vi.advanceTimersByTimeAsync(RENEW_BACKOFF_MS[0]! + 1000);
      expect(t.host.opened).toHaveLength(3);
      expect(t.store.value?.token).toBe("second-token-bbbb");
      expect(t.auth.status().state).toBe("signed_in");
    });

    it("keeps waiting after the stored token, and a new token in the same window still wins", async () => {
      const t = await renewing();
      t.host.onOpen = (surface) => {
        surface.sendBearer("first-token-aaaa");
        setTimeout(() => surface.sendBearer("second-token-bbbb"), 10_000);
      };
      await vi.advanceTimersByTimeAsync(9 * MIN + 1000 + 15_000);
      expect(t.store.value?.token).toBe("second-token-bbbb");
    });

    it("treats the stored token from the window's own session read like its bearer", async () => {
      const t = await renewing();
      t.host.onOpen = (surface) => {
        surface.session = sessionJson("first-token-aaaa", T0 + 10 * MIN);
      };
      await vi.advanceTimersByTimeAsync(9 * MIN + 1000 + REFRESH_WAIT_MS + 1000);
      expect(t.introspected.filter((asked) => asked === "first-token-aaaa")).toHaveLength(1); // the sign-in's only
      expect(t.store.value?.token).toBe("first-token-aaaa");
      expect(t.auth.status().state).toBe("signed_in");
    });

    it("stays signed in past the token's end while a renewal runs", async () => {
      const t = await renewing();
      t.host.fetchSessionJson = () => new Promise<unknown>(() => undefined);
      await vi.advanceTimersByTimeAsync(10 * MIN + 2000);
      expect(t.auth.status().state).toBe("signed_in");
    });
  });

  it("does not wait for a session read that never answers: backoff goes on and sign-in still opens a window", async () => {
    const t = await signedIn();
    t.host.fetchSessionJson = () => new Promise<unknown>(() => undefined);
    await vi.advanceTimersByTimeAsync(9 * MIN + 1000 + SESSION_READ_TIMEOUT_MS + REFRESH_WAIT_MS + 100);
    // The one fallback window has come and gone; a retry is waiting.
    expect(t.host.opened).toHaveLength(1);
    expect(t.auth.status().state).toBe("signed_in");
    await vi.advanceTimersByTimeAsync(RENEW_BACKOFF_MS[0]! + SESSION_READ_TIMEOUT_MS + 5000);
    expect(t.auth.status().state).toBe("expired");
    t.host.onOpen = (surface) => surface.sendBearer("second-token-bbbb");
    const run = t.auth.signIn();
    // Learning the end also asks the hung endpoint once, and gives up after its time limit.
    await vi.advanceTimersByTimeAsync(SESSION_READ_TIMEOUT_MS + 100);
    const status = await run;
    expect(t.host.opened.at(-1)!.visible).toBe(true);
    expect(status.state).toBe("signed_in");
    expect(t.store.value?.token).toBe("second-token-bbbb");
  });

  it("counts the same token a little past its end as the site's own, not as a failure", async () => {
    const t = await signedIn();
    t.host.session = (n: number) =>
      n <= 2 ? sessionJson("first-token-aaaa", T0 + 10 * MIN) : sessionJson("second-token-bbbb", T0 + 22 * MIN);
    t.host.sessionReads = 0;
    await vi.advanceTimersByTimeAsync(10 * MIN + SAME_TOKEN_GRACE_MS + 100);
    // Reads at 9 min (same) and just after the end (same, a clock-skew's worth late): no window.
    expect(t.host.sessionReads).toBe(2);
    expect(t.host.opened).toHaveLength(0);
    await vi.advanceTimersByTimeAsync(REFRESH_FLOOR_MS + 100);
    expect(t.store.value?.token).toBe("second-token-bbbb");
    expect(t.host.opened).toHaveLength(0);
  });

  it("stops asking every 15 minutes once the site's own sign-in has ended", async () => {
    const t = await signedIn();
    t.host.session = {};
    t.host.sessionReads = 0;
    await vi.advanceTimersByTimeAsync(9 * MIN + 1000);
    // Still within the token's life: nothing said yet, and no window for an ended sign-in.
    expect(t.host.sessionReads).toBe(1);
    expect(t.auth.status().state).toBe("signed_in");
    await vi.advanceTimersByTimeAsync(MIN + SAME_TOKEN_GRACE_MS + 100);
    expect(t.host.sessionReads).toBe(2);
    expect(t.auth.status().state).toBe("expired");
    expect(t.broadcasts.at(-1)!.state).toBe("expired");
    await vi.advanceTimersByTimeAsync(SITE_SIGNED_OUT_RETRY_MS - 10_000);
    expect(t.host.sessionReads).toBe(2);
    await vi.advanceTimersByTimeAsync(10_000);
    expect(t.host.sessionReads).toBe(3);
    expect(t.host.opened).toHaveLength(0);
  });

  it("renews at once at launch when the stored token has already ended", async () => {
    const t = setup({ "second-token-bbbb": { body: { active: true, username: "anna", exp: null } } });
    t.store.value = { token: "first-token-aaaa", expires_at: new Date(T0 - HOUR).toISOString(), source: "signin" };
    t.host.session = sessionJson("second-token-bbbb", T0 + 12 * MIN);
    t.auth.init();
    await vi.advanceTimersByTimeAsync(10);
    expect(t.store.value?.token).toBe("second-token-bbbb");
  });

  it("renews on waking from sleep when the token ran out, and keeps its plan otherwise", async () => {
    const t = await signedIn();
    t.host.session = sessionJson("second-token-bbbb", T0 + 12 * MIN);
    t.host.sessionReads = 0;
    t.auth.wake();
    await vi.advanceTimersByTimeAsync(10);
    expect(t.host.sessionReads).toBe(0);
    vi.setSystemTime(T0 + 30 * MIN);
    t.auth.wake();
    await vi.advanceTimersByTimeAsync(10);
    expect(t.host.sessionReads).toBe(1);
  });

  it("starts renewing again with resume() after dispose", async () => {
    const t = await signedIn();
    t.auth.dispose();
    t.host.session = sessionJson("second-token-bbbb", T0 + 22 * MIN);
    t.host.sessionReads = 0;
    await vi.advanceTimersByTimeAsync(30 * MIN);
    expect(t.host.sessionReads).toBe(0);
    t.auth.resume();
    await vi.advanceTimersByTimeAsync(10);
    expect(t.host.sessionReads).toBe(1);
    expect(t.store.value?.token).toBe("second-token-bbbb");
  });

  it("does not schedule a renewal when disposed while the engine is being told", async () => {
    const t = setup({ "user-token-abcd": user(T0 + 10 * MIN) });
    let release!: () => void;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    t.engine.setSession = async () => gate;
    t.host.onOpen = (surface) => surface.sendBearer("user-token-abcd");
    const run = t.auth.signIn();
    await vi.advanceTimersByTimeAsync(50);
    t.auth.dispose();
    release();
    await run;
    t.host.sessionReads = 0;
    await vi.advanceTimersByTimeAsync(HOUR);
    expect(t.host.sessionReads).toBe(0);
  });

  it("keeps a waiting renewal when a sign-in window is closed with nothing", async () => {
    const t = await signedIn();
    t.host.session = null;
    // Into the backoff: the first read failed, the fallback window came and went.
    await vi.advanceTimersByTimeAsync(9 * MIN + 1000 + REFRESH_WAIT_MS + 100);
    t.host.sessionReads = 0;
    t.host.onOpen = (surface) => queueMicrotask(() => surface.close());
    expect((await t.auth.signIn()).state).toBe("signed_in");
    t.host.session = sessionJson("second-token-bbbb", T0 + 22 * MIN);
    await vi.advanceTimersByTimeAsync(RENEW_BACKOFF_MS[0]! + 1000);
    // The final read at the close, then the renewal's own.
    expect(t.host.sessionReads).toBe(2);
    expect(t.store.value?.token).toBe("second-token-bbbb");
  });

  it("does not take a guest or anonymous token as a renewal", async () => {
    const t = await signedIn();
    t.host.session = sessionJson("anon-token-0000", T0 + 22 * MIN, { anon: true });
    await vi.advanceTimersByTimeAsync(30 * MIN);
    expect(t.auth.status().state).toBe("expired");
    expect(t.store.value?.token).toBe("first-token-aaaa");
    expect(t.introspected.filter((x) => x === "anon-token-0000")).toHaveLength(0);
  });

  it("stays signed out when the sign-out comes during a pending renewal read", async () => {
    const t = await signedIn();
    let release!: (value: unknown) => void;
    const gate = new Promise<unknown>((resolve) => {
      release = resolve;
    });
    t.host.fetchSessionJson = async () => gate;
    await vi.advanceTimersByTimeAsync(9 * MIN + 1000);
    await t.auth.signOut();
    release(sessionJson("second-token-bbbb", T0 + 22 * MIN));
    await vi.advanceTimersByTimeAsync(60 * MIN);
    expect(t.store.value).toBeNull();
    expect(t.engine.session.at(-1)).toBeNull();
    expect(t.auth.status().state).toBe("signed_out");
    expect(t.host.opened).toHaveLength(0);
  });

  it("signs in again from expired", async () => {
    const t = await signedIn();
    t.host.session = null;
    await vi.advanceTimersByTimeAsync(30 * MIN);
    expect(t.auth.status().state).toBe("expired");

    t.host.onOpen = (surface) => surface.sendBearer("second-token-bbbb");
    const status = await t.auth.signIn();
    expect(status.state).toBe("signed_in");
    expect(t.store.value?.token).toBe("second-token-bbbb");
  });

  it("schedules a renewal for a token stored by an earlier launch", async () => {
    const t = setup({ "second-token-bbbb": { body: { active: true, username: "anna", exp: null } } });
    t.store.value = { token: "first-token-aaaa", expires_at: new Date(T0 + HOUR).toISOString(), source: "signin" };
    t.host.session = sessionJson("second-token-bbbb", T0 + 2 * HOUR);
    t.auth.init();
    await vi.advanceTimersByTimeAsync(HOUR);
    expect(t.store.value?.token).toBe("second-token-bbbb");
    expect(t.host.opened).toHaveLength(0);
  });

  it("never renews a pasted token", async () => {
    const t = setup();
    await t.auth.savePastedToken("pasted-token-1234");
    await vi.advanceTimersByTimeAsync(48 * HOUR);
    expect(t.host.opened).toHaveLength(0);
    expect(t.host.sessionReads).toBe(0);
    expect(t.auth.status().state).toBe("pasted");
  });
});

describe("signing out", () => {
  it("clears the store, the partition and the engine, and says so", async () => {
    const t = setup({ "user-token-abcd": user(T0 + 10 * HOUR) });
    t.host.onOpen = (surface) => surface.sendBearer("user-token-abcd");
    await t.auth.signIn();
    t.broadcasts.length = 0;

    const status = await t.auth.signOut();

    expect(status.state).toBe("signed_out");
    expect(t.store.value).toBeNull();
    expect(t.host.cleared).toBe(1);
    expect(t.engine.session.at(-1)).toBeNull();
    expect(t.broadcasts).toEqual([status]);

    // No renewal is left waiting.
    t.host.opened.length = 0;
    await vi.advanceTimersByTimeAsync(24 * HOUR);
    expect(t.host.opened).toHaveLength(0);
  });

  it("closes a window that is open", async () => {
    const t = setup();
    const run = t.auth.signIn();
    await vi.advanceTimersByTimeAsync(10);
    await t.auth.signOut();
    expect((await run).state).toBe("signed_out");
    expect(t.host.opened[0]!.surface.closed).toBe(true);
  });
});

describe("a pasted token", () => {
  it("is stored as pasted, handed to the engine, and answered with a status only", async () => {
    const t = setup();
    const status = await t.auth.savePastedToken("  pasted-token-1234  ");
    expect(t.store.value).toEqual({ token: "pasted-token-1234", expires_at: null, source: "pasted" });
    expect(t.engine.session).toEqual(["pasted-token-1234"]);
    expect(status).toEqual({ state: "pasted", masked: "••••1234", expires_at: null, secure_storage: true });
    expect(JSON.stringify(status)).not.toContain("pasted-token-1234");
    expect(t.broadcasts).toEqual([status]);
  });

  it("an empty one removes the token", async () => {
    const t = setup();
    await t.auth.savePastedToken("pasted-token-1234");
    const status = await t.auth.savePastedToken("   ");
    expect(status.state).toBe("signed_out");
    expect(t.store.value).toBeNull();
    expect(t.engine.session.at(-1)).toBeNull();
  });

  it("refuses what is not text", async () => {
    const t = setup();
    await expect(t.auth.savePastedToken(42)).rejects.toThrow("text");
    await expect(t.auth.savePastedToken("x".repeat(9000))).rejects.toThrow("too long");
  });

  it("is reported as unsecured when storage cannot keep it", async () => {
    const t = setup();
    t.store.secure = false;
    expect((await t.auth.savePastedToken("pasted-token-1234")).secure_storage).toBe(false);
  });
});

describe("when the engine starts", () => {
  it("hands over the stored token every time", async () => {
    const t = setup();
    t.store.value = { token: "stored-token-5555", expires_at: null, source: "pasted" };
    await t.auth.onEngineStarted();
    await t.auth.onEngineStarted();
    expect(t.engine.session).toEqual(["stored-token-5555", "stored-token-5555"]);
  });

  it("hands over nothing when signed out", async () => {
    const t = setup();
    await t.auth.onEngineStarted();
    expect(t.engine.session).toEqual([]);
  });

  it("moves a legacy token once: save, blank the file, then push", async () => {
    const t = setup();
    t.engine.legacy = "legacy-token-7777";
    const order: string[] = [];
    const save = t.store.save.bind(t.store);
    t.store.save = (s) => {
      order.push("save");
      return save(s);
    };
    const blank = t.engine.blankLegacy.bind(t.engine);
    t.engine.blankLegacy = async () => {
      order.push("blank");
      return blank();
    };
    const push = t.engine.setSession.bind(t.engine);
    t.engine.setSession = async (token) => {
      order.push("push");
      return push(token);
    };

    await t.auth.onEngineStarted();

    expect(order).toEqual(["save", "blank", "push"]);
    expect(t.store.value).toEqual({ token: "legacy-token-7777", expires_at: null, source: "pasted" });
    expect(t.engine.session).toEqual(["legacy-token-7777"]);
    expect(t.auth.status().state).toBe("pasted");
  });

  it("leaves the config file alone without secure storage", async () => {
    const t = setup();
    t.store.secure = false;
    t.engine.legacy = "legacy-token-7777";
    await t.auth.onEngineStarted();
    expect(t.engine.blanked).toBe(0);
    expect(t.engine.legacy).toBe("legacy-token-7777");
    expect(t.store.value).toBeNull();
  });

  it("does not blank the file when the token did not reach secure storage", async () => {
    const t = setup();
    t.store.save = () => false;
    t.engine.legacy = "legacy-token-7777";
    await t.auth.onEngineStarted();
    expect(t.engine.blanked).toBe(0);
  });

  it("finishes a migration that stopped half way, and keeps a newer sign-in while blanking the file", async () => {
    const half = setup();
    half.store.value = { token: "legacy-token-7777", expires_at: null, source: "pasted" };
    half.engine.legacy = "legacy-token-7777";
    await half.auth.migrateLegacyToken();
    expect(half.engine.blanked).toBe(1);

    const newer = setup();
    newer.store.value = { token: "signed-in-token-1", expires_at: null, source: "signin" };
    newer.engine.legacy = "legacy-token-7777";
    await newer.auth.migrateLegacyToken();
    expect(newer.store.value.token).toBe("signed-in-token-1");
    // The file's copy is stale either way and does not stay behind in the clear.
    expect(newer.engine.blanked).toBe(1);
  });

  it("does not ask secure storage when the config file holds no token", async () => {
    const t = setup();
    await t.auth.onEngineStarted();
    t.auth.status();
    expect(t.store.secureAsks).toBe(0);
  });

  it("runs the migration once per launch", async () => {
    const t = setup();
    const take = vi.spyOn(t.engine, "takeLegacy");
    await t.auth.onEngineStarted();
    await t.auth.onEngineStarted();
    expect(take).toHaveBeenCalledTimes(1);
  });

  it("carries on when the migration fails", async () => {
    const t = setup();
    t.store.value = { token: "stored-token-5555", expires_at: null, source: "pasted" };
    t.engine.takeLegacy = async () => {
      throw new Error("engine down");
    };
    await t.auth.onEngineStarted();
    expect(t.engine.session).toEqual(["stored-token-5555"]);
  });
});

describe("the sign-in window's rules", () => {
  type Handler = (...args: never[]) => unknown;
  function fakeElectron(packaged: boolean) {
    const windows: Array<{
      options: Record<string, unknown>;
      contents: {
        handlers: Map<string, Handler>;
        openHandler: ((d: { url: string }) => { action: string; overrideBrowserWindowOptions?: Record<string, unknown> }) | null;
      };
      loaded: string[];
    }> = [];
    class FakeWindow {
      static last: FakeWindow;
      loaded: string[] = [];
      webContents: {
        handlers: Map<string, Handler>;
        openHandler: ((d: { url: string }) => { action: string; overrideBrowserWindowOptions?: Record<string, unknown> }) | null;
        setWindowOpenHandler: (h: never) => void;
        on: (name: string, h: Handler) => void;
      };
      constructor(public options: Record<string, unknown>) {
        const handlers = new Map<string, Handler>();
        this.webContents = {
          handlers,
          openHandler: null,
          setWindowOpenHandler(h) {
            this.openHandler = h as never;
          },
          on(name, h) {
            handlers.set(name, h);
          },
        };
        windows.push(this as never);
        FakeWindow.last = this;
      }
      closedListeners: Array<() => void> = [];
      removeMenu() {}
      on(name: string, listener: () => void) {
        if (name === "closed") this.closedListeners.push(listener);
      }
      isDestroyed() {
        return false;
      }
      /** A page can cancel `close()` (beforeunload), so nothing here may rely on it. */
      close() {
        throw new Error("close() can be cancelled by the page: use destroy()");
      }
      destroy() {
        for (const listener of this.closedListeners) listener();
      }
      async loadURL(url: string) {
        this.loaded.push(url);
      }
    }
    const sessionHandlers = new Map<string, (...args: never[]) => unknown>();
    const permission: { request?: (c: (ok: boolean) => void) => void; check?: () => boolean } = {};
    const filters: unknown[] = [];
    const session = {
      setPermissionRequestHandler: (h: (a: unknown, b: unknown, cb: (ok: boolean) => void) => void) => {
        permission.request = (cb) => h(null, "media", cb);
      },
      setPermissionCheckHandler: (h: () => boolean) => {
        permission.check = h;
      },
      webRequest: {
        onBeforeSendHeaders: (filter: unknown, listener: unknown) => filters.push({ filter, listener }),
      },
      on: (name: string, handler: (...args: never[]) => unknown) => sessionHandlers.set(name, handler),
      fetch: vi.fn(),
    };
    return { FakeWindow, windows, session, sessionHandlers, permission, filters, packaged };
  }

  async function host(packaged: boolean) {
    const { ElectronSignInHost } = await import("./beatportAuth");
    const { beatportEndpoints } = await import("./beatportAuthRules");
    const fake = fakeElectron(packaged);
    const endpoints = beatportEndpoints({}, { packaged, e2e: false });
    const h = new ElectronSignInHost({
      BrowserWindow: fake.FakeWindow as never,
      session: fake.session as never,
      parent: () => ({ id: 1 }) as never,
      packaged,
      endpoints,
    });
    return { h, fake, endpoints };
  }

  it("is sandboxed, isolated, in its own partition, without a preload", async () => {
    const { h, fake, endpoints } = await host(true);
    h.open({ visible: true });
    const options = fake.windows[0]!.options as { modal: boolean; webPreferences: Record<string, unknown>; width: number; height: number };
    expect(options.modal).toBe(true);
    expect([options.width, options.height]).toEqual([480, 720]);
    expect(options.webPreferences).toMatchObject({
      partition: "persist:beatport-signin",
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false,
      devTools: false,
    });
    expect(options.webPreferences).not.toHaveProperty("preload");
    expect(fake.FakeWindow.last.loaded).toEqual([endpoints.signInUrl]);
  });

  it("loads the site's home page, not the sign-in page, in a hidden renewal window", async () => {
    const { h, fake, endpoints } = await host(true);
    h.open({ visible: false });
    expect(fake.FakeWindow.last.loaded).toEqual([endpoints.siteUrl]);
    expect(endpoints.siteUrl).toBe("https://www.beatport.com/");
  });

  it("reads the session with the partition's cookies, a time limit, and the token's end on this clock", async () => {
    const { h, fake } = await host(true);
    const server = Date.now() + 90_000;
    const body = { token: { accessToken: "a", accessTokenExpires: server + 600_000 } };
    fake.session.fetch.mockResolvedValue(
      new Response(JSON.stringify(body), { status: 200, headers: { date: new Date(server).toUTCString() } }),
    );
    const json = (await h.fetchSessionJson()) as { token: { accessTokenExpires: number } };
    const init = fake.session.fetch.mock.calls[0]![1] as RequestInit;
    expect(init.credentials).toBe("include");
    expect(init.signal).toBeInstanceOf(AbortSignal);
    // The server runs 90 s ahead: its end is moved 90 s earlier (to within the Date header's second).
    expect(Math.abs(json.token.accessTokenExpires - (server + 600_000 - 90_000))).toBeLessThan(2000);
    fake.session.fetch.mockRejectedValue(new Error("offline"));
    expect(await h.fetchSessionJson()).toBeNull();
  });

  it("keeps developer tools only in an unpackaged build, and a hidden window is not modal", async () => {
    const { h, fake } = await host(false);
    h.open({ visible: false });
    const options = fake.windows[0]!.options as { show: boolean; modal?: boolean; webPreferences: { devTools: boolean } };
    expect(options.webPreferences.devTools).toBe(true);
    expect(options.show).toBe(false);
    expect(options.modal).toBeUndefined();
  });

  it("denies every permission", async () => {
    const { fake } = await host(true);
    const answers: boolean[] = [];
    fake.permission.request!((ok) => answers.push(ok));
    expect(answers).toEqual([false]);
    expect(fake.permission.check!()).toBe(false);
  });

  it("listens to the API's requests on this partition only", async () => {
    const { fake, endpoints } = await host(true);
    expect(fake.filters).toHaveLength(1);
    expect((fake.filters[0] as { filter: unknown }).filter).toEqual({ urls: [`${endpoints.apiBase}/*`] });
  });

  it("cancels a navigation or redirect to a page that is not allowed", async () => {
    const { h, fake } = await host(true);
    h.open({ visible: true });
    for (const name of ["will-navigate", "will-redirect"]) {
      const handler = fake.FakeWindow.last.webContents.handlers.get(name) as unknown as (e: { preventDefault: () => void }, url: string) => void;
      const refused = vi.fn();
      handler({ preventDefault: refused }, "https://evil.example/");
      handler({ preventDefault: refused }, "http://www.beatport.com/");
      expect(refused).toHaveBeenCalledTimes(2);
      const allowed = vi.fn();
      handler({ preventDefault: allowed }, "https://account.beatport.com/login");
      handler({ preventDefault: allowed }, "https://accounts.google.com/o/oauth2/auth");
      expect(allowed).not.toHaveBeenCalled();
    }
  });

  it("allows a popup only to an allowed page, in the same partition, with no preload", async () => {
    const { h, fake } = await host(true);
    h.open({ visible: true });
    const open = fake.FakeWindow.last.webContents.openHandler!;
    expect(open({ url: "https://evil.example/" })).toEqual({ action: "deny" });
    expect(open({ url: "javascript:alert(1)" })).toEqual({ action: "deny" });
    const popup = open({ url: "https://accounts.google.com/o/oauth2/auth" });
    expect(popup.action).toBe("allow");
    expect(popup.overrideBrowserWindowOptions!.webPreferences).toMatchObject({
      partition: "persist:beatport-signin",
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false,
    });
    expect(popup.overrideBrowserWindowOptions!.webPreferences).not.toHaveProperty("preload");
  });

  it("allows no popup at all from a hidden window", async () => {
    const { h, fake } = await host(true);
    h.open({ visible: false });
    expect(fake.FakeWindow.last.webContents.openHandler!({ url: "https://accounts.google.com/" })).toEqual({ action: "deny" });
  });

  it("passes the bearer on to the window that is open and changes nothing", async () => {
    const { h, fake } = await host(true);
    const surface = h.open({ visible: true });
    const seen: string[] = [];
    surface.onBearer((t) => seen.push(t));
    const listener = (fake.filters[0] as { listener: (d: unknown, cb: (r: unknown) => void) => void }).listener;
    const callback = vi.fn();
    const headers = { Authorization: "Bearer from-the-wire-1234" };
    listener({ requestHeaders: headers }, callback);
    expect(seen).toEqual(["from-the-wire-1234"]);
    expect(callback).toHaveBeenCalledWith({ requestHeaders: headers });
  });

  it("cancels every download", async () => {
    const { fake } = await host(true);
    const event = { preventDefault: vi.fn() };
    (fake.sessionHandlers.get("will-download") as unknown as (e: typeof event) => void)(event);
    expect(event.preventDefault).toHaveBeenCalled();
  });

  it("allows an about:blank popup, whose navigation is then checked", async () => {
    const { h, fake } = await host(true);
    h.open({ visible: true });
    const contents = fake.FakeWindow.last.webContents;
    expect(contents.openHandler!({ url: "about:blank" }).action).toBe("allow");

    const child = fakePopup();
    (contents.handlers.get("did-create-window") as unknown as (c: unknown) => void)(child);
    const navigate = child.webContents.handlers.get("will-navigate") as unknown as (
      e: { preventDefault: () => void },
      url: string,
    ) => void;
    const refused = vi.fn();
    navigate({ preventDefault: refused }, "https://evil.example/");
    expect(refused).toHaveBeenCalledOnce();
    const allowed = vi.fn();
    navigate({ preventDefault: allowed }, "https://accounts.google.com/signin");
    expect(allowed).not.toHaveBeenCalled();
  });

  it("denies about:blank from a hidden window", async () => {
    const { h, fake } = await host(true);
    h.open({ visible: false });
    expect(fake.FakeWindow.last.webContents.openHandler!({ url: "about:blank" })).toEqual({ action: "deny" });
  });

  it("closes the popups it opened when the sign-in is closed", async () => {
    const { h, fake } = await host(true);
    const surface = h.open({ visible: true });
    const child = fakePopup();
    (fake.FakeWindow.last.webContents.handlers.get("did-create-window") as unknown as (c: unknown) => void)(child);
    surface.close();
    expect(child.destroy).toHaveBeenCalled();
    expect(child.close).not.toHaveBeenCalled();
  });

  it("logs the window's pages by host and path only, and who closed it", async () => {
    const { ElectronSignInHost } = await import("./beatportAuth");
    const { beatportEndpoints } = await import("./beatportAuthRules");
    const fake = fakeElectron(true);
    const log: Array<[string, Record<string, unknown> | undefined]> = [];
    const h = new ElectronSignInHost({
      BrowserWindow: fake.FakeWindow as never,
      session: fake.session as never,
      parent: () => ({ id: 1 }) as never,
      packaged: true,
      endpoints: beatportEndpoints({}, { packaged: true, e2e: false }),
      log: (event, fields) => log.push([event, fields]),
    });
    const surface = h.open({ visible: true });
    const handlers = fake.FakeWindow.last.webContents.handlers;
    const call = (name: string, ...args: unknown[]) => (handlers.get(name) as unknown as (...a: unknown[]) => void)(...args);
    call("did-navigate", {}, "https://www.beatport.com/api/auth/callback/beatport?code=SECRET&state=abc#frag", 200);
    call("did-redirect-navigation", { url: "https://x.example/new?token=SECRET" }, "https://www.beatport.com/?code=SECRET", false, true);
    call("did-fail-load", {}, -105, "ERR_NAME_NOT_RESOLVED", "https://www.beatport.com/home?code=SECRET", true);
    call("did-fail-load", {}, -3, "ERR_ABORTED", "https://www.beatport.com/frame", false);
    const refused = vi.fn();
    call("will-navigate", { preventDefault: refused }, "https://evil.example/steal?code=SECRET");
    expect(refused).toHaveBeenCalled();
    surface.close();

    expect(log).toEqual([
      ["window", { mode: "visible" }],
      ["nav", { kind: "window", host: "www.beatport.com", path: "/api/auth/callback/*" }],
      ["redirect", { kind: "window", host: "www.beatport.com", path: "/" }],
      ["load-failed", { kind: "window", code: -105, host: "www.beatport.com" }],
      ["refused", { kind: "window", host: "evil.example", path: "/steal" }],
      ["closed", { by: "app" }],
      ["destroyed", undefined],
    ]);
    expect(JSON.stringify(log)).not.toMatch(/SECRET|code=|frag/);
  });

  it("logs a window the person closed as closed by the person", async () => {
    const { ElectronSignInHost } = await import("./beatportAuth");
    const { beatportEndpoints } = await import("./beatportAuthRules");
    const fake = fakeElectron(true);
    const events: string[] = [];
    const h = new ElectronSignInHost({
      BrowserWindow: fake.FakeWindow as never,
      session: fake.session as never,
      parent: () => ({ id: 1 }) as never,
      packaged: true,
      endpoints: beatportEndpoints({}, { packaged: true, e2e: false }),
      log: (event, fields) => events.push(`${event} ${fields?.by ?? ""}`.trim()),
    });
    h.open({ visible: false });
    for (const listener of fake.FakeWindow.last.closedListeners) listener();
    expect(events).toEqual(["window", "closed person"]);
  });

  it("regression: C20 closes the sign-in window with destroy(), which a page cannot cancel", async () => {
    const { h, fake } = await host(true);
    const closed = vi.fn();
    const surface = h.open({ visible: true });
    surface.onClosed(closed);
    expect(() => surface.close()).not.toThrow();
    expect(closed).toHaveBeenCalledOnce();
    expect(fake.FakeWindow.last).toBeDefined();
  });
});

function fakePopup() {
  const handlers = new Map<string, Handler>();
  return {
    close: vi.fn(() => {
      throw new Error("close() can be cancelled by the page: use destroy()");
    }),
    destroy: vi.fn(),
    isDestroyed: () => false,
    on: vi.fn(),
    webContents: {
      handlers,
      setWindowOpenHandler: vi.fn(),
      on: (name: string, h: Handler) => handlers.set(name, h),
    },
  };
}
type Handler = (...args: never[]) => unknown;
