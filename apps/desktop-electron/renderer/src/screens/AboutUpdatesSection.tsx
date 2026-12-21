import { useEffect, useState, type ReactNode } from "react";

import type { AppBuildInfo, UpdateState, WhatsNew as WhatsNewNotes } from "../api/cuepointBridge.types";
import { appVersion, versionWords } from "../components/AboutDialog";
import { Button } from "../components/Button";
import { Notice } from "../components/Notice";
import { SettingsActions, SettingsHint, SettingsStatus } from "./SettingsParts";
import { formatDayTimeInSentence } from "../format/dates";
import { WhatsNew } from "../components/updates/WhatsNew";
import { downloadWords, installFailed } from "../components/updates/UpdateReadyPanel";
import { useRestartFlow } from "../components/updates/useRestartFlow";
import { useUpdateState } from "../components/updates/useUpdateState";
import { whenWorkEnds } from "../components/updates/restartStore";
import "./aboutUpdates.css";

/** A test build's version ends in `-test.N`; people are told it is a test version. */
function isTestVersion(version: string | null | undefined): boolean {
  return version !== null && version !== undefined && /-test\.\d+$/.test(version);
}

/** "Last checked today, 10:42 AM" in the person's own clock; nothing when it never has (the state says so, M425). */
function lastCheckedWords(iso: string | null): string | null {
  if (iso === null) return null;
  const when = formatDayTimeInSentence(iso);
  return when === "" ? null : `Last checked ${when}`;
}

/** The state in words, and the second line some states add. */
function stateWords(state: UpdateState | null, installed: boolean | null): { main: string; more?: string } {
  if (state === null) return { main: "Updates are checked in the installed app." };
  switch (state.status) {
    case "idle":
      // A run from source never checks. An installed app has simply not checked yet (the first
      // check comes ten seconds after launch); nothing is said until the build is known.
      if (installed === null) return { main: "" };
      return { main: installed ? (state.lastCheckedAt === null ? "Not checked yet" : "") : "Updates are checked in the installed app." };
    case "checking":
      return { main: "Checking for updates…" };
    case "up-to-date":
      // Not "up to date": the Library header says that, and two lines with the words collide (M425).
      return { main: "You have the newest version" };
    case "downloading":
      return { main: state.version ? `Downloading ${state.version}…` : "Downloading the update…" };
    case "ready":
      return { main: "Update ready" };
    case "manual":
      return {
        main: state.version ? `CuePoint ${state.version} is out` : "A new version of CuePoint is out",
        more:
          state.manualReason === "linux"
            ? "Updates on Linux are installed by hand."
            : state.manualReason === "needs-newer-macos"
              ? "It needs a newer version of macOS than this Mac has, so CuePoint stays on this version."
              : "CuePoint cannot replace itself from where it is installed. Download the new version.",
      };
    case "failed":
      if (state.error === "install-failed") {
        // ELECTRON-F: the Download button beside it runs the installer by hand.
        return {
          main: state.version ? `CuePoint ${state.version} did not install.` : "The update did not install.",
          more: "CuePoint will try again later, or download the installer and run it. Your library and settings stay as they are.",
        };
      }
      return {
        main:
          state.error === "download-failed"
            ? "The update did not download. CuePoint will try again later."
            : "Could not check for updates. You may be offline.",
      };
  }
}

/** Restart now for a ready update, asking first while work runs (DEC-173). Mounted only when ready. */
function ReadyActions() {
  const flow = useRestartFlow();
  if (flow.waiting) {
    return (
      <div className="about-updates__row">
        <span>{whenWorkEnds(flow.work)}</span>
        <Button variant="secondary" onClick={flow.stopWaiting}>
          Cancel restart
        </Button>
      </div>
    );
  }
  if (flow.confirming) {
    return (
      <Notice kind="info" className="about-updates__ask" role="group" aria-label="Restart CuePoint">
        <p>
          {flow.unknown
            ? "CuePoint could not tell whether work is still running."
            : `${flow.work ?? "Background work"} is still running.`}
        </p>
        {/* One vocabulary with the update dialog (M279): Restart now is the main button, in the place
            the first Restart now was; the careful choice beside it; Later puts the question away. */}
        <div className="about-updates__row">
          <Button variant="primary" onClick={flow.restartNow}>
            Restart now
          </Button>
          {!flow.unknown && (
            <Button variant="secondary" onClick={flow.restartWhenDone}>
              Restart when done
            </Button>
          )}
          {/* Focus lands here, so a second Enter on the button that was pressed cannot pick another. */}
          <Button variant="secondary" onClick={flow.cancel} autoFocus>
            Later
          </Button>
        </div>
      </Notice>
    );
  }
  return (
    <div className="about-updates__row">
      <Button variant="primary" onClick={flow.request}>
        Restart now
      </Button>
    </div>
  );
}

/**
 * Settings › About & updates (DIST-07): the build, what the updater is doing in words, the time
 * of the last check, and the buttons that act on it.
 */
export function AboutUpdatesSection({ actions }: { actions?: ReactNode } = {}) {
  const state = useUpdateState();
  const [build, setBuild] = useState<AppBuildInfo | null>(null);
  const [buildKnown, setBuildKnown] = useState(() => !window.cuepoint?.buildInfo);
  const [notes, setNotes] = useState<WhatsNewNotes | null>(null);
  const [notesOpen, setNotesOpen] = useState(false);
  const bridge = window.cuepoint?.updates;

  useEffect(() => {
    let live = true;
    void window.cuepoint
      ?.buildInfo?.()
      .then((info) => {
        if (live) setBuild(info);
      })
      .catch(() => {
        // The version above still shows.
      })
      .finally(() => {
        if (live) setBuildKnown(true);
      });
    return () => {
      live = false;
    };
  }, []);

  // Installed: a packaged build, or an older main that does not say (it has the updater, so it is one).
  const installed = !buildKnown ? null : build ? build.environment === "production" : true;
  const words = stateWords(state, installed);
  const status = state?.status ?? "idle";
  // `||`, not `??`: a version that came through empty is no version.
  const version = state?.currentVersion || build?.version || null;
  const checkable = status !== "idle" || installed === true;
  const busy = status === "checking" || status === "downloading";
  // Where nothing can be checked (a run from source), one line says so and there is no button to grey (M442).
  const lastChecked = checkable ? lastCheckedWords(state?.lastCheckedAt ?? null) : null;

  return (
    <div className="about-updates">
      {/* The one place the version is written on this page: "Version 1.2.3 (build abc1234)" (C118). */}
      <SettingsStatus className="about-updates__version" data-testid="settings-version">
        {`Version ${versionWords(version ?? appVersion(build), build)}`}
        {isTestVersion(version) && " · test version"}
      </SettingsStatus>
      <div className="about-updates__state">
        {/* Announced politely. The percentage is beside the words, so it does not repeat them as it moves. */}
        {words.main !== "" && (
          <SettingsStatus aria-live="polite" tone={status === "failed" ? "warning" : undefined}>
            {words.main}
          </SettingsStatus>
        )}
        {status === "downloading" && state?.progress != null && (
          <SettingsHint>{`${Math.round(state.progress)}%`}</SettingsHint>
        )}
        {words.more && <SettingsHint>{words.more}</SettingsHint>}
      </div>
      {lastChecked !== null && <SettingsHint>{lastChecked}</SettingsHint>}
      {status === "ready" && <ReadyActions />}
      <SettingsActions>
        {checkable && (
          <Button variant="secondary" softDisabled={busy} onClick={() => void bridge?.check().catch(() => undefined)}>
            Check for updates
          </Button>
        )}
        {status === "manual" && (
          <Button variant="primary" onClick={() => void bridge?.openReleasePage("update")}>
            Download
          </Button>
        )}
        {installFailed(state) && (
          <Button variant="primary" onClick={() => void bridge?.openReleasePage("installer").catch(() => undefined)}>
            {downloadWords(state?.version ?? null)}
          </Button>
        )}
        {bridge && (
          <Button
            variant="secondary"
            onClick={() => {
              void bridge
                .getNotes()
                .then((found) => {
                  setNotes(found);
                  setNotesOpen(true);
                })
                .catch(() => undefined);
            }}
          >
            What's new
          </Button>
        )}
        {actions}
      </SettingsActions>
      {notes && <WhatsNew notes={notes} open={notesOpen} onClose={() => setNotesOpen(false)} />}
    </div>
  );
}
