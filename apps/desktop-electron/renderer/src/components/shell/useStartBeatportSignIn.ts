import { useCallback, useSyncExternalStore } from "react";
import { useNavigate } from "react-router-dom";

import { couldNot } from "../../format/words";
import { settingsFocusState } from "../../screens/settingsLink";

/**
 * Starts the Beatport sign-in (F4 B): the status strip's "Sign in to Beatport" and Clean's
 * "Sign in to match" are this one action. Main does the signing in; this only asks for it and says
 * whether it is waiting or could not open the window. With no desktop bridge, or a token from the
 * environment (which outranks any sign-in), there is no window to open, so it goes to Settings.
 * The same rules as Discover's `BeatportSignInButton`.
 *
 * The waiting and the problem are one small store shared by every caller (the strip and Clean are
 * both mounted), so a second `start` while the window is open does nothing.
 */
interface SignInState {
  busy: boolean;
  problem: string | null;
}

let state: SignInState = { busy: false, problem: null };
const listeners = new Set<() => void>();

function setState(next: SignInState): void {
  state = next;
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** Forget the shared state (tests). */
export function resetBeatportSignInForTests(): void {
  setState({ busy: false, problem: null });
}

export function useStartBeatportSignIn(): { start: () => Promise<void>; busy: boolean; problem: string | null } {
  const navigate = useNavigate();
  const { busy, problem } = useSyncExternalStore(
    subscribe,
    () => state,
    () => state,
  );

  const start = useCallback(async () => {
    if (state.busy) return;
    const bridge = window.cuepoint?.beatportSignIn;
    if (!bridge) {
      navigate("/settings", { state: settingsFocusState("beatport-token") });
      return;
    }
    setState({ busy: true, problem: null });
    try {
      const current = await window.cuepoint?.getBeatportAuth?.().catch(() => null);
      if (current?.state === "env") {
        navigate("/settings", { state: settingsFocusState("beatport-token") });
        return;
      }
      await bridge();
    } catch {
      setState({ busy: true, problem: couldNot("open the Beatport sign-in") });
    } finally {
      setState({ busy: false, problem: state.problem });
    }
  }, [navigate]);

  return { start, busy, problem };
}
