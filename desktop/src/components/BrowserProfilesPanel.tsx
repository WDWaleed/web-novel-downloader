import { useQueryClient } from "@tanstack/react-query";
import {
  CircleAlert,
  Globe,
  LoaderCircle,
  RefreshCw,
  ShieldCheck,
  Trash2,
  X,
} from "lucide-react";
import { useState } from "react";

import {
  closeProfileBrowser,
  openProfileBrowser,
  queryKeys,
  resetProfile,
  testProfile,
  useProfilesQuery,
} from "../api/queries";
import type { Profile, ProfileTestResult } from "../api/types";
import { profileSourceLabel } from "../lib/profiles";
import { ResetProfileDialog } from "./ResetProfileDialog";

type ProfileAction = "open" | "close" | "test";

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function profileBadge(profile: Profile): { label: string; className: string } {
  if (profile.browser_open) {
    return { label: "Browser open", className: "profile-badge is-open" };
  }
  if (profile.exists) {
    return { label: "Profile saved", className: "profile-badge is-saved" };
  }
  return { label: "Not created yet", className: "profile-badge" };
}

function testResultLabel(result: ProfileTestResult): string {
  if (result.ok) {
    return "Profile OK";
  }
  if (result.status === "challenge_required") {
    return "Verification needed";
  }
  return "Test failed";
}

/**
 * Settings panel for the Fenrir Realm and Royal Road persistent browser
 * profiles: show each path, open the visible profile browser, test the
 * profile, and reset it after explicit confirmation.
 */
export function BrowserProfilesPanel() {
  const queryClient = useQueryClient();
  const profilesQuery = useProfilesQuery();
  const [busy, setBusy] = useState<{ source: string; action: ProfileAction } | null>(
    null,
  );
  const [notices, setNotices] = useState<Record<string, string>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [testResults, setTestResults] = useState<Record<string, ProfileTestResult>>(
    {},
  );
  const [resetTarget, setResetTarget] = useState<Profile | null>(null);
  const [resetBusy, setResetBusy] = useState(false);
  const [resetError, setResetError] = useState<string | null>(null);

  const profiles = (profilesQuery.data?.profiles ?? []).filter(
    (profile) => profile.supports_profile,
  );

  function refreshProfiles() {
    void queryClient.invalidateQueries({ queryKey: queryKeys.profiles });
  }

  function isBusy(source: string) {
    return busy?.source === source || resetBusy;
  }

  function clearFeedback(source: string) {
    setNotices((current) => {
      const next = { ...current };
      delete next[source];
      return next;
    });
    setErrors((current) => {
      const next = { ...current };
      delete next[source];
      return next;
    });
  }

  async function handleOpen(profile: Profile) {
    if (isBusy(profile.source)) {
      return;
    }
    const label = profileSourceLabel(profile.source);
    clearFeedback(profile.source);
    setBusy({ source: profile.source, action: "open" });
    try {
      const updated = await openProfileBrowser(profile.source);
      setNotices((current) => ({
        ...current,
        [profile.source]: updated.browser_open
          ? `${label} browser opened. Complete any verification in the browser window, then close it.`
          : `${label} browser closed before it could open. Try again.`,
      }));
      refreshProfiles();
    } catch (caught) {
      setErrors((current) => ({
        ...current,
        [profile.source]: errorMessage(caught),
      }));
      refreshProfiles();
    } finally {
      setBusy(null);
    }
  }

  async function handleClose(profile: Profile) {
    if (isBusy(profile.source)) {
      return;
    }
    const label = profileSourceLabel(profile.source);
    clearFeedback(profile.source);
    setBusy({ source: profile.source, action: "close" });
    try {
      await closeProfileBrowser(profile.source);
      setNotices((current) => ({
        ...current,
        [profile.source]: `${label} browser closed. The profile is saved for later runs.`,
      }));
      refreshProfiles();
    } catch (caught) {
      setErrors((current) => ({
        ...current,
        [profile.source]: errorMessage(caught),
      }));
    } finally {
      setBusy(null);
    }
  }

  async function handleTest(profile: Profile) {
    if (isBusy(profile.source)) {
      return;
    }
    clearFeedback(profile.source);
    setBusy({ source: profile.source, action: "test" });
    try {
      const result = await testProfile(profile.source);
      setTestResults((current) => ({ ...current, [profile.source]: result }));
    } catch (caught) {
      setErrors((current) => ({
        ...current,
        [profile.source]: errorMessage(caught),
      }));
    } finally {
      setBusy(null);
    }
  }

  function openReset(profile: Profile) {
    if (isBusy(profile.source)) {
      return;
    }
    setResetError(null);
    setResetTarget(profile);
  }

  async function handleResetConfirm() {
    if (!resetTarget || resetBusy) {
      return;
    }
    const source = resetTarget.source;
    const label = profileSourceLabel(source);
    setResetBusy(true);
    setResetError(null);
    try {
      const result = await resetProfile(source, true);
      setResetTarget(null);
      setTestResults((current) => {
        const next = { ...current };
        delete next[source];
        return next;
      });
      setNotices((current) => ({
        ...current,
        [source]: result.removed
          ? `${label} browser profile removed.`
          : `No ${label} profile was found; nothing was deleted.`,
      }));
      refreshProfiles();
    } catch (caught) {
      setResetError(errorMessage(caught));
    } finally {
      setResetBusy(false);
    }
  }

  return (
    <section className="panel">
      <p className="eyebrow">Browser profiles</p>
      <h2 className="panel-title">Source verification profiles</h2>
      <p className="panel-copy">
        Fenrir Realm and Royal Road each keep their own persistent browser
        profile for human verification challenges. Profiles are never shared
        between sources, and WNDownloader never solves CAPTCHAs automatically.
      </p>

      {profilesQuery.isLoading ? (
        <p className="panel-copy" role="status">
          Loading browser profiles…
        </p>
      ) : null}

      {profilesQuery.isError ? (
        <div className="add-error" role="alert">
          <CircleAlert aria-hidden="true" />
          <p>{errorMessage(profilesQuery.error)}</p>
          <button
            type="button"
            className="button-secondary"
            onClick={() => void profilesQuery.refetch()}
          >
            <RefreshCw aria-hidden="true" />
            Retry
          </button>
        </div>
      ) : null}

      {profiles.length > 0 ? (
        <ul className="profile-list">
          {profiles.map((profile) => {
            const label = profileSourceLabel(profile.source);
            const badge = profileBadge(profile);
            const rowBusy = busy?.source === profile.source ? busy.action : null;
            const testResult = testResults[profile.source];
            return (
              <li key={profile.source} className="profile-row">
                <div className="profile-heading">
                  <div>
                    <h3 className="profile-name">{label}</h3>
                    <p className="profile-path break-all">
                      {profile.path ?? "Profile path unavailable"}
                    </p>
                  </div>
                  <span className={badge.className}>{badge.label}</span>
                </div>

                <div className="profile-actions">
                  {profile.browser_open ? (
                    <button
                      type="button"
                      className="button-secondary"
                      onClick={() => void handleClose(profile)}
                      disabled={isBusy(profile.source)}
                    >
                      {rowBusy === "close" ? (
                        <LoaderCircle className="spin" aria-hidden="true" />
                      ) : (
                        <X aria-hidden="true" />
                      )}
                      Close browser
                    </button>
                  ) : (
                    <button
                      type="button"
                      className="button-secondary"
                      onClick={() => void handleOpen(profile)}
                      disabled={isBusy(profile.source)}
                    >
                      {rowBusy === "open" ? (
                        <LoaderCircle className="spin" aria-hidden="true" />
                      ) : (
                        <Globe aria-hidden="true" />
                      )}
                      Open browser
                    </button>
                  )}
                  <button
                    type="button"
                    className="button-secondary"
                    onClick={() => void handleTest(profile)}
                    disabled={isBusy(profile.source) || profile.browser_open}
                  >
                    {rowBusy === "test" ? (
                      <LoaderCircle className="spin" aria-hidden="true" />
                    ) : (
                      <ShieldCheck aria-hidden="true" />
                    )}
                    Test profile
                  </button>
                  <button
                    type="button"
                    className="button-secondary"
                    onClick={() => openReset(profile)}
                    disabled={isBusy(profile.source) || !profile.exists}
                  >
                    <Trash2 aria-hidden="true" />
                    Reset profile
                  </button>
                </div>

                {notices[profile.source] ? (
                  <p className="profile-notice" role="status">
                    {notices[profile.source]}
                  </p>
                ) : null}

                {testResult ? (
                  <p
                    className={
                      testResult.ok
                        ? "profile-result is-ok"
                        : "profile-result is-warning"
                    }
                    role="status"
                  >
                    {`${testResultLabel(testResult)} — ${testResult.message}`}
                  </p>
                ) : null}

                {errors[profile.source] ? (
                  <div className="add-error" role="alert">
                    <CircleAlert aria-hidden="true" />
                    <p>{errors[profile.source]}</p>
                  </div>
                ) : null}
              </li>
            );
          })}
        </ul>
      ) : null}

      <ResetProfileDialog
        profile={resetTarget}
        busy={resetBusy}
        error={resetError}
        onClose={() => {
          if (!resetBusy) {
            setResetTarget(null);
            setResetError(null);
          }
        }}
        onConfirm={() => void handleResetConfirm()}
      />
    </section>
  );
}
