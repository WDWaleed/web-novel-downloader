import * as Dialog from "@radix-ui/react-dialog";
import { CircleAlert, Hammer, LoaderCircle, X } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";

import type { Novel, RebuildOptions } from "../api/types";

type RebuildState = "all" | "complete" | "removed";

interface RebuildSelectedDialogProps {
  open: boolean;
  novel: Novel;
  busy: boolean;
  error: string | null;
  onOpenChange: (open: boolean) => void;
  onConfirm: (options: RebuildOptions) => void;
}

function parseOrdinal(raw: string): number | null | "invalid" {
  const trimmed = raw.trim();
  if (!trimmed) {
    return null;
  }
  if (!/^\d+$/.test(trimmed)) {
    return "invalid";
  }
  const value = Number(trimmed);
  return Number.isSafeInteger(value) && value >= 1 ? value : "invalid";
}

function describeInterval(start: number | null, end: number | null): string {
  if (start !== null && end !== null) {
    return `Chapters ${start} to ${end}`;
  }
  if (start !== null) {
    return `Chapters from ${start} onward`;
  }
  if (end !== null) {
    return `Chapters up to ${end}`;
  }
  return "All chapters";
}

function describeState(state: RebuildState, currentRemoteOnly: boolean): string {
  if (state === "removed") {
    return "Retained removed chapters only";
  }
  if (state === "complete") {
    return currentRemoteOnly
      ? "Current remote complete chapters only"
      : "Complete chapters only";
  }
  return currentRemoteOnly
    ? "Current remote complete chapters only (retained removed excluded)"
    : "Complete and retained removed chapters";
}

/**
 * Queue an EPUB rebuild from an explicit ordinal range and/or chapter state.
 * Retained removed chapters are included unless the user limits the rebuild
 * to current remote chapters. The previous EPUB is kept if the rebuild fails.
 */
export function RebuildSelectedDialog({
  open,
  novel,
  busy,
  error,
  onOpenChange,
  onConfirm,
}: RebuildSelectedDialogProps) {
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [state, setState] = useState<RebuildState>("all");
  const [currentRemoteOnly, setCurrentRemoteOnly] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setStart("");
      setEnd("");
      setState("all");
      setCurrentRemoteOnly(false);
      setLocalError(null);
    }
  }, [open]);

  const startValue = parseOrdinal(start);
  const endValue = parseOrdinal(end);
  const interval = describeInterval(
    typeof startValue === "number" ? startValue : null,
    typeof endValue === "number" ? endValue : null,
  );
  const scope = describeState(state, currentRemoteOnly);
  const visibleError = localError ?? error;

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) {
      return;
    }
    if (startValue === "invalid" || endValue === "invalid") {
      setLocalError("Chapter numbers must be whole numbers of 1 or more.");
      return;
    }
    if (
      typeof startValue === "number" &&
      typeof endValue === "number" &&
      startValue > endValue
    ) {
      setLocalError("Start chapter must be less than or equal to end chapter.");
      return;
    }
    setLocalError(null);
    const options: RebuildOptions = { build: true, state };
    if (typeof startValue === "number") {
      options.start = startValue;
    }
    if (typeof endValue === "number") {
      options.end = endValue;
    }
    if (currentRemoteOnly) {
      options.current_remote_only = true;
    }
    onConfirm(options);
  }

  return (
    <Dialog.Root
      open={open}
      onOpenChange={(next) => {
        if (!busy) {
          onOpenChange(next);
        }
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="dialog-overlay" />
        <Dialog.Content className="dialog-content update-dialog rebuild-dialog">
          <div className="dialog-heading">
            <div>
              <Dialog.Title className="dialog-title">
                Rebuild selected EPUB
              </Dialog.Title>
              <Dialog.Description className="dialog-description">
                Compile a new EPUB for {novel.title} from an explicit chapter
                range or state. Retained removed chapters stay included unless
                you choose current remote chapters only.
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

          <form onSubmit={handleSubmit}>
            <div className="rebuild-fields">
              <label className="add-field">
                <span className="add-field-label">Start chapter</span>
                <input
                  type="number"
                  min={1}
                  step={1}
                  inputMode="numeric"
                  placeholder="First ordinal"
                  value={start}
                  onChange={(event) => {
                    setStart(event.target.value);
                    setLocalError(null);
                  }}
                  disabled={busy}
                />
              </label>
              <label className="add-field">
                <span className="add-field-label">End chapter</span>
                <input
                  type="number"
                  min={1}
                  step={1}
                  inputMode="numeric"
                  placeholder="Last ordinal"
                  value={end}
                  onChange={(event) => {
                    setEnd(event.target.value);
                    setLocalError(null);
                  }}
                  disabled={busy}
                />
              </label>
              <label className="add-field">
                <span className="add-field-label">Chapter state</span>
                <select
                  value={state}
                  onChange={(event) => {
                    const next = event.target.value as RebuildState;
                    setState(next);
                    if (next === "removed") {
                      setCurrentRemoteOnly(false);
                    }
                    setLocalError(null);
                  }}
                  disabled={busy}
                >
                  <option value="all">Complete + retained removed</option>
                  <option value="complete">Complete only</option>
                  <option value="removed">Retained removed only</option>
                </select>
              </label>
            </div>

            <label className="rebuild-check">
              <input
                type="checkbox"
                checked={currentRemoteOnly}
                onChange={(event) => {
                  const checked = event.target.checked;
                  if (checked && state === "removed") {
                    setState("all");
                  }
                  setCurrentRemoteOnly(checked);
                  setLocalError(null);
                }}
                disabled={busy}
              />
              <span>
                <strong>Current remote chapters only</strong>
                <small>Exclude retained removed chapters from the rebuild.</small>
              </span>
            </label>

            <dl className="update-summary">
              <div>
                <dt>Selected range</dt>
                <dd>{interval}</dd>
              </div>
              <div>
                <dt>Chapter state</dt>
                <dd>{scope}</dd>
              </div>
              <div>
                <dt>Rebuild rule</dt>
                <dd>
                  Matched chapters are compiled in ordinal order from saved
                  files. If the rebuild fails, the previous EPUB stays intact.
                </dd>
              </div>
            </dl>

            {visibleError ? (
              <div className="add-error" role="alert">
                <CircleAlert aria-hidden="true" />
                <p>{visibleError}</p>
              </div>
            ) : null}

            <div className="dialog-actions">
              <Dialog.Close asChild>
                <button
                  type="button"
                  className="button-secondary"
                  disabled={busy}
                >
                  Cancel
                </button>
              </Dialog.Close>
              <button
                type="submit"
                className="button-primary"
                disabled={busy}
              >
                {busy ? (
                  <>
                    <LoaderCircle className="spin" aria-hidden="true" />
                    Starting...
                  </>
                ) : (
                  <>
                    <Hammer aria-hidden="true" />
                    Start rebuild
                  </>
                )}
              </button>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
