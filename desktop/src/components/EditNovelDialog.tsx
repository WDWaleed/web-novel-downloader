import * as Dialog from "@radix-ui/react-dialog";
import {
  CircleAlert,
  LoaderCircle,
  Palette,
  RefreshCw,
  RotateCcw,
  Save,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import {
  useEffect,
  useId,
  useRef,
  useState,
  type ChangeEvent,
  type FormEvent,
} from "react";

import { ApiError } from "../api/client";
import {
  patchNovel,
  refreshNovelCover,
  removeNovelCoverOverride,
  resetNovelCss,
  setNovelCss,
  uploadNovelCover,
} from "../api/queries";
import type { Novel, NovelPatch } from "../api/types";
import { NovelCover } from "./NovelCover";

const COVER_TYPES = new Set(["image/jpeg", "image/png", "image/webp"]);
const MAX_COVER_BYTES = 5 * 1024 * 1024;
const MAX_CSS_BYTES = 1024 * 1024;
const INVALID_FILENAME = /[<>:"/\\|?*\u0000-\u001f]/;
const INTERVALS = [
  { value: 60, label: "Hourly" },
  { value: 360, label: "Every 6 hours" },
  { value: 720, label: "Every 12 hours" },
  { value: 1440, label: "Daily" },
  { value: 10080, label: "Weekly" },
] as const;

type CoverAction = "refresh" | "upload" | "remove";
type CssAction = "upload" | "reset";

function messageFor(caught: unknown, fallback: string): string {
  if (caught instanceof ApiError) {
    return caught.message;
  }
  if (caught instanceof Error) {
    return caught.message;
  }
  return fallback;
}

function fileName(path: string): string {
  return path.split(/[\\/]/).pop() || path;
}

function intervalOptions(current: number) {
  if (INTERVALS.some((option) => option.value === current)) {
    return INTERVALS;
  }
  return [...INTERVALS, { value: current, label: `Every ${current} minutes` }];
}

export function EditNovelDialog({
  open,
  novel,
  onOpenChange,
  onSaved,
}: {
  open: boolean;
  novel: Novel;
  onOpenChange: (open: boolean) => void;
  onSaved?: (novel: Novel, message?: string) => void;
}) {
  const [title, setTitle] = useState(novel.title);
  const [author, setAuthor] = useState(novel.author);
  const [description, setDescription] = useState(novel.description);
  const [language, setLanguage] = useState(novel.language);
  const [epubFilename, setEpubFilename] = useState(novel.epub_filename ?? "");
  const [autoUpdate, setAutoUpdate] = useState(novel.auto_update);
  const [autoApply, setAutoApply] = useState(novel.auto_apply_updates);
  const [interval, setInterval] = useState(novel.check_interval_minutes);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [coverBusy, setCoverBusy] = useState<CoverAction | null>(null);
  const [coverError, setCoverError] = useState<string | null>(null);
  const [cssBusy, setCssBusy] = useState<CssAction | null>(null);
  const [cssError, setCssError] = useState<string | null>(null);
  const fieldId = useId();
  const coverInput = useRef<HTMLInputElement>(null);
  const cssInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) {
      return;
    }
    setTitle(novel.title);
    setAuthor(novel.author);
    setDescription(novel.description);
    setLanguage(novel.language);
    setEpubFilename(novel.epub_filename ?? "");
    setAutoUpdate(novel.auto_update);
    setAutoApply(novel.auto_apply_updates);
    setInterval(novel.check_interval_minutes);
    setSaving(false);
    setError(null);
    setCoverBusy(null);
    setCoverError(null);
    setCssBusy(null);
    setCssError(null);
    // Reset only when the dialog opens, so cover/CSS actions never discard
    // unsaved metadata edits.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, novel.id]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const cleanTitle = title.trim();
    const cleanAuthor = author.trim();
    const cleanDescription = description.trim();
    const cleanLanguage = language.trim() || "en";
    const cleanFilename = epubFilename.trim();
    if (!cleanTitle) {
      setError("Title cannot be blank.");
      return;
    }
    if (
      cleanFilename &&
      (INVALID_FILENAME.test(cleanFilename) ||
        cleanFilename === "." ||
        cleanFilename === "..")
    ) {
      setError(
        "EPUB filename cannot contain path separators or reserved characters.",
      );
      return;
    }

    const patch: NovelPatch = {};
    if (cleanTitle !== novel.title) {
      patch.title = cleanTitle;
    }
    if (cleanAuthor !== novel.author) {
      patch.author = cleanAuthor;
    }
    if (cleanDescription !== novel.description) {
      patch.description = cleanDescription;
    }
    if (cleanLanguage !== novel.language) {
      patch.language = cleanLanguage;
    }
    if (cleanFilename !== (novel.epub_filename ?? "")) {
      patch.epub_filename = cleanFilename;
    }
    if (autoUpdate !== novel.auto_update) {
      patch.auto_update = autoUpdate;
    }
    if (autoApply !== novel.auto_apply_updates) {
      patch.auto_apply_updates = autoApply;
    }
    if (interval !== novel.check_interval_minutes) {
      patch.check_interval_minutes = interval;
    }
    if (Object.keys(patch).length === 0) {
      onOpenChange(false);
      return;
    }

    setSaving(true);
    setError(null);
    try {
      const updated = await patchNovel(novel.id, patch);
      onSaved?.(updated, "Metadata saved.");
      onOpenChange(false);
    } catch (caught) {
      setError(messageFor(caught, "Could not save the metadata."));
    } finally {
      setSaving(false);
    }
  }

  async function handleCoverSelected(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) {
      return;
    }
    setCoverError(null);
    if (!COVER_TYPES.has(file.type)) {
      setCoverError("Choose a JPEG, PNG, or WebP image.");
      return;
    }
    if (file.size > MAX_COVER_BYTES) {
      setCoverError("Cover images must be 5 MB or smaller.");
      return;
    }
    setCoverBusy("upload");
    try {
      const updated = await uploadNovelCover(novel.id, file);
      onSaved?.(updated, "Cover updated.");
    } catch (caught) {
      setCoverError(messageFor(caught, "Could not upload the cover image."));
    } finally {
      setCoverBusy(null);
    }
  }

  async function handleCoverRefresh() {
    setCoverError(null);
    setCoverBusy("refresh");
    try {
      const updated = await refreshNovelCover(novel.id);
      onSaved?.(updated, "Cover refreshed from source.");
    } catch (caught) {
      setCoverError(
        messageFor(caught, "Could not refresh the cover from the source."),
      );
    } finally {
      setCoverBusy(null);
    }
  }

  async function handleCoverRemove() {
    setCoverError(null);
    setCoverBusy("remove");
    try {
      const updated = await removeNovelCoverOverride(novel.id);
      onSaved?.(updated, "Cover override removed.");
    } catch (caught) {
      setCoverError(messageFor(caught, "Could not remove the cover override."));
    } finally {
      setCoverBusy(null);
    }
  }

  async function handleCssSelected(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) {
      return;
    }
    setCssError(null);
    if (!file.name.toLocaleLowerCase().endsWith(".css")) {
      setCssError("Choose a .css stylesheet.");
      return;
    }
    if (file.size > MAX_CSS_BYTES) {
      setCssError("Stylesheets must be 1 MB or smaller.");
      return;
    }
    let content: string;
    try {
      content = await file.text();
    } catch {
      setCssError("Could not read the stylesheet file.");
      return;
    }
    if (!content.trim()) {
      setCssError("The stylesheet is empty.");
      return;
    }
    setCssBusy("upload");
    try {
      const updated = await setNovelCss(novel.id, content);
      onSaved?.(updated, "Stylesheet saved.");
    } catch (caught) {
      setCssError(messageFor(caught, "Could not save the stylesheet."));
    } finally {
      setCssBusy(null);
    }
  }

  async function handleCssReset() {
    setCssError(null);
    setCssBusy("reset");
    try {
      const updated = await resetNovelCss(novel.id);
      onSaved?.(updated, "Stylesheet reset.");
    } catch (caught) {
      setCssError(messageFor(caught, "Could not reset the stylesheet."));
    } finally {
      setCssBusy(null);
    }
  }

  const canSave = title.trim().length > 0 && !saving;
  const coverLabel =
    novel.cover_origin === "local"
      ? "Local override"
      : novel.cover_origin === "source"
        ? "Source cover"
        : "No cover yet";
  const coverTone =
    novel.cover_origin === "local"
      ? "accent"
      : novel.cover_origin === "source"
        ? "success"
        : "muted";
  const intervals = intervalOptions(interval);

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="dialog-overlay" />
        <Dialog.Content className="dialog-content edit-dialog">
          <div className="dialog-heading">
            <div>
              <Dialog.Title className="dialog-title">
                Edit novel
              </Dialog.Title>
              <Dialog.Description className="dialog-description">
                Correct metadata, manage the cover, and tune updates. Source
                metadata is never changed.
              </Dialog.Description>
            </div>
            <Dialog.Close asChild>
              <button
                type="button"
                className="icon-button"
                aria-label="Close"
              >
                <X aria-hidden="true" />
              </button>
            </Dialog.Close>
          </div>

          {error ? (
            <div className="add-error" role="alert">
              <CircleAlert aria-hidden="true" />
              <p>{error}</p>
            </div>
          ) : null}

          <form className="edit-form" onSubmit={handleSubmit} noValidate>
            <section className="edit-section">
              <h3 className="edit-section-title">Metadata</h3>

              <div className="edit-fields">
                <label className="add-field">
                  <span className="add-field-label" id={`${fieldId}-title`}>
                    Title
                  </span>
                  <input
                    value={title}
                    onChange={(event) => setTitle(event.target.value)}
                    aria-labelledby={`${fieldId}-title`}
                    maxLength={500}
                    disabled={saving}
                    autoFocus
                  />
                </label>

                <label className="add-field">
                  <span className="add-field-label" id={`${fieldId}-author`}>
                    Author
                  </span>
                  <input
                    value={author}
                    onChange={(event) => setAuthor(event.target.value)}
                    aria-labelledby={`${fieldId}-author`}
                    maxLength={500}
                    disabled={saving}
                  />
                </label>

                <label className="add-field">
                  <span
                    className="add-field-label"
                    id={`${fieldId}-description`}
                  >
                    Description
                  </span>
                  <textarea
                    value={description}
                    onChange={(event) => setDescription(event.target.value)}
                    aria-labelledby={`${fieldId}-description`}
                    rows={4}
                    maxLength={20000}
                    disabled={saving}
                  />
                </label>

                <div className="edit-field-row">
                  <label className="add-field">
                    <span
                      className="add-field-label"
                      id={`${fieldId}-language`}
                    >
                      Language
                    </span>
                    <input
                      value={language}
                      onChange={(event) => setLanguage(event.target.value)}
                      aria-labelledby={`${fieldId}-language`}
                      maxLength={35}
                      placeholder="en"
                      disabled={saving}
                    />
                  </label>

                  <label className="add-field">
                    <span
                      className="add-field-label"
                      id={`${fieldId}-epub`}
                    >
                      EPUB filename
                    </span>
                    <input
                      value={epubFilename}
                      onChange={(event) =>
                        setEpubFilename(event.target.value)
                      }
                      aria-labelledby={`${fieldId}-epub`}
                      maxLength={200}
                      placeholder="Defaults to the title"
                      disabled={saving}
                    />
                  </label>
                </div>

                <div className="edit-field-row">
                  <label className="add-field">
                    <span
                      className="add-field-label"
                      id={`${fieldId}-interval`}
                    >
                      Check interval
                    </span>
                    <select
                      value={interval}
                      onChange={(event) =>
                        setInterval(Number(event.target.value))
                      }
                      aria-labelledby={`${fieldId}-interval`}
                      disabled={saving || !autoUpdate}
                    >
                      {intervals.map((option) => (
                        <option key={option.value} value={option.value}>
                          {option.label}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>

                <label className="edit-check">
                  <input
                    type="checkbox"
                    checked={autoUpdate}
                    onChange={(event) =>
                      setAutoUpdate(event.target.checked)
                    }
                    disabled={saving}
                  />
                  <span>
                    <strong>Auto-update</strong>
                    <small>
                      Check the source on a schedule and refresh the update
                      badge.
                    </small>
                  </span>
                </label>

                <label className="edit-check">
                  <input
                    type="checkbox"
                    checked={autoApply}
                    onChange={(event) => setAutoApply(event.target.checked)}
                    disabled={saving}
                  />
                  <span>
                    <strong>Auto-apply updates</strong>
                    <small>
                      Download new chapters automatically after a check finds
                      them.
                    </small>
                  </span>
                </label>
              </div>
            </section>

            <section className="edit-section" aria-labelledby={`${fieldId}-cover`}>
              <div className="edit-section-heading">
                <h3 className="edit-section-title" id={`${fieldId}-cover`}>
                  Cover
                </h3>
                <span className={`badge badge--${coverTone}`}>{coverLabel}</span>
              </div>

              <div className="edit-cover-row">
                <NovelCover novel={novel} className="edit-cover-preview" />
                <div className="edit-cover-actions">
                  <button
                    type="button"
                    className="button-secondary"
                    onClick={() => void handleCoverRefresh()}
                    disabled={!novel.cover_url || coverBusy !== null}
                    title={
                      novel.cover_url
                        ? "Download the current cover from the source."
                        : "The source did not provide a cover URL."
                    }
                  >
                    {coverBusy === "refresh" ? (
                      <LoaderCircle className="spin" aria-hidden="true" />
                    ) : (
                      <RefreshCw aria-hidden="true" />
                    )}
                    Refresh from source
                  </button>
                  <button
                    type="button"
                    className="button-secondary"
                    onClick={() => coverInput.current?.click()}
                    disabled={coverBusy !== null}
                  >
                    {coverBusy === "upload" ? (
                      <LoaderCircle className="spin" aria-hidden="true" />
                    ) : (
                      <Upload aria-hidden="true" />
                    )}
                    Upload image
                  </button>
                  <button
                    type="button"
                    className="button-secondary"
                    onClick={() => void handleCoverRemove()}
                    disabled={
                      novel.cover_origin !== "local" || coverBusy !== null
                    }
                    title={
                      novel.cover_origin === "local"
                        ? "Fall back to the source cover."
                        : "No local override is active."
                    }
                  >
                    {coverBusy === "remove" ? (
                      <LoaderCircle className="spin" aria-hidden="true" />
                    ) : (
                      <Trash2 aria-hidden="true" />
                    )}
                    Remove override
                  </button>
                  <input
                    ref={coverInput}
                    type="file"
                    accept="image/jpeg,image/png,image/webp"
                    className="sr-only"
                    aria-label="Cover image file"
                    onChange={(event) => void handleCoverSelected(event)}
                  />
                  <p className="add-field-hint">
                    JPEG, PNG, or WebP up to 5 MB. A local override wins over
                    the source cover.
                  </p>
                </div>
              </div>

              {coverError ? (
                <div className="add-error" role="alert">
                  <CircleAlert aria-hidden="true" />
                  <p>{coverError}</p>
                </div>
              ) : null}
            </section>

            <section className="edit-section" aria-labelledby={`${fieldId}-css`}>
              <div className="edit-section-heading">
                <h3 className="edit-section-title" id={`${fieldId}-css`}>
                  EPUB appearance
                </h3>
                <span className="badge badge--muted">
                  {novel.css_path ? "Custom stylesheet" : "Bundled stylesheet"}
                </span>
              </div>
              <p className="add-field-hint">
                {novel.css_path
                  ? `Override: ${fileName(novel.css_path)}. It is applied to the next rebuild.`
                  : "The bundled stylesheet is used when rebuilding EPUBs."}
              </p>
              <div className="edit-cover-actions">
                <button
                  type="button"
                  className="button-secondary"
                  onClick={() => cssInput.current?.click()}
                  disabled={cssBusy !== null}
                >
                  {cssBusy === "upload" ? (
                    <LoaderCircle className="spin" aria-hidden="true" />
                  ) : (
                    <Palette aria-hidden="true" />
                  )}
                  Choose CSS file
                </button>
                <button
                  type="button"
                  className="button-secondary"
                  onClick={() => void handleCssReset()}
                  disabled={!novel.css_path || cssBusy !== null}
                >
                  {cssBusy === "reset" ? (
                    <LoaderCircle className="spin" aria-hidden="true" />
                  ) : (
                    <RotateCcw aria-hidden="true" />
                  )}
                  Reset to default
                </button>
                <input
                  ref={cssInput}
                  type="file"
                  accept=".css,text/css"
                  className="sr-only"
                  aria-label="Stylesheet file"
                  onChange={(event) => void handleCssSelected(event)}
                />
              </div>
              {cssError ? (
                <div className="add-error" role="alert">
                  <CircleAlert aria-hidden="true" />
                  <p>{cssError}</p>
                </div>
              ) : null}
            </section>

            <div className="dialog-actions">
              <Dialog.Close asChild>
                <button
                  type="button"
                  className="button-secondary"
                  disabled={saving}
                >
                  Cancel
                </button>
              </Dialog.Close>
              <button
                type="submit"
                className="button-primary"
                disabled={!canSave}
              >
                {saving ? (
                  <>
                    <LoaderCircle className="spin" aria-hidden="true" />
                    Saving…
                  </>
                ) : (
                  <>
                    <Save aria-hidden="true" />
                    Save changes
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
