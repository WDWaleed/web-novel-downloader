import * as Dialog from "@radix-ui/react-dialog";
import { CircleAlert, LoaderCircle, Trash2, X } from "lucide-react";

import type { Profile } from "../api/types";
import { profileSourceLabel } from "../lib/profiles";

/**
 * Explicit confirmation before deleting one source's persistent browser
 * profile. Only that source's folder is removed; the other source's profile
 * is never touched.
 */
export function ResetProfileDialog({
  profile,
  busy,
  error,
  onClose,
  onConfirm,
}: {
  profile: Profile | null;
  busy: boolean;
  error: string | null;
  onClose: () => void;
  onConfirm: () => void;
}) {
  if (!profile) {
    return null;
  }
  const label = profileSourceLabel(profile.source);

  return (
    <Dialog.Root
      open
      onOpenChange={(next) => {
        if (!next && !busy) {
          onClose();
        }
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="dialog-overlay" />
        <Dialog.Content className="dialog-content update-dialog reset-profile-dialog">
          <div className="dialog-heading">
            <div>
              <Dialog.Title className="dialog-title">
                Reset the {label} browser profile?
              </Dialog.Title>
              <Dialog.Description className="dialog-description">
                This deletes the {label} profile folder, including cookies and
                verification state for this source. It cannot be undone.
              </Dialog.Description>
            </div>
            <Dialog.Close asChild>
              <button
                type="button"
                className="icon-button"
                aria-label="Close"
                disabled={busy}
              >
                <X aria-hidden="true" />
              </button>
            </Dialog.Close>
          </div>

          <div className="reset-profile-path">
            <span className="eyebrow">Profile folder</span>
            <code className="break-all">{profile.path ?? "Unavailable"}</code>
          </div>

          <p className="panel-copy">
            Only the {label} profile is deleted. Profiles are never shared
            between sources, so the other source&apos;s profile is not touched.
          </p>

          {error ? (
            <div className="add-error" role="alert">
              <CircleAlert aria-hidden="true" />
              <p>{error}</p>
            </div>
          ) : null}

          <div className="dialog-actions">
            <button
              type="button"
              className="button-secondary"
              onClick={onClose}
              disabled={busy}
            >
              Cancel
            </button>
            <button
              type="button"
              className="button-danger"
              onClick={onConfirm}
              disabled={busy}
            >
              {busy ? (
                <>
                  <LoaderCircle className="spin" aria-hidden="true" />
                  Resetting…
                </>
              ) : (
                <>
                  <Trash2 aria-hidden="true" />
                  Reset profile
                </>
              )}
            </button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
