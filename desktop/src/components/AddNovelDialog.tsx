import * as Dialog from "@radix-ui/react-dialog";
import {
  ArrowLeft,
  Check,
  CircleAlert,
  LoaderCircle,
  Plus,
  Search,
  TriangleAlert,
  X,
} from "lucide-react";
import { useId, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router";

import { ApiError } from "../api/client";
import {
  addNovel,
  previewNovel,
  type LibrarySource,
} from "../api/queries";
import type { Capabilities, Novel, NovelPreview } from "../api/types";
import { pluralize, titleInitials } from "../lib/format";
import { isValidSlug, slugifyTitle } from "../lib/slug";
import { detectSourceFromUrl, sourceLabel } from "../lib/sources";

type Pending = "preview" | "add" | null;

interface DialogError {
  message: string;
}

interface Duplicate {
  id: string;
  title: string;
  chapter_count?: number | null;
}

const SOURCES: { value: LibrarySource; label: string }[] = [
  { value: "novelight", label: "Novelight" },
  { value: "fenrirealm", label: "Fenrir Realm" },
  { value: "royalroad", label: "Royal Road" },
];

/** Accept only absolute http(s) URLs before asking the service to fetch one. */
function httpUrl(value: string): string | null {
  try {
    const url = new URL(value.trim());
    if (url.protocol !== "http:" && url.protocol !== "https:") {
      return null;
    }
    if (!url.hostname) {
      return null;
    }
    return url.toString();
  } catch {
    return null;
  }
}

function detailString(details: unknown, key: string): string | undefined {
  if (!details || typeof details !== "object") {
    return undefined;
  }
  const value = (details as Record<string, unknown>)[key];
  return typeof value === "string" ? value : undefined;
}

function messageFor(caught: unknown): string {
  if (caught instanceof ApiError) {
    if (caught.code === "challenge_required") {
      return "The source asked for a browser challenge. Try the preview again in a moment.";
    }
    return caught.message;
  }
  return "Something went wrong while talking to the local service.";
}

function capabilityNotes(
  capabilities: Capabilities,
): { label: string; supported: boolean }[] {
  return [
    {
      label: capabilities.has_index ? "Chapter index" : "Sequential chapters",
      supported: capabilities.has_index,
    },
    {
      label: capabilities.has_stable_ids
        ? "Stable chapter IDs"
        : "Positional chapter IDs",
      supported: capabilities.has_stable_ids,
    },
    {
      label: capabilities.supports_diff_update
        ? "Delta updates"
        : "Full index refresh",
      supported: capabilities.supports_diff_update,
    },
    {
      label: capabilities.supports_build_only
        ? "Rebuild without downloading"
        : "Download required to rebuild",
      supported: capabilities.supports_build_only,
    },
  ];
}

export function AddNovelDialog({
  open,
  onOpenChange,
  onAdded,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onAdded?: (novel: Novel) => void;
}) {
  const [url, setUrl] = useState("");
  const [source, setSource] = useState<LibrarySource | "">("");
  const [preview, setPreview] = useState<NovelPreview | null>(null);
  const [title, setTitle] = useState("");
  const [slug, setSlug] = useState("");
  const [slugEdited, setSlugEdited] = useState(false);
  const [autoUpdate, setAutoUpdate] = useState(true);
  const [pending, setPending] = useState<Pending>(null);
  const [error, setError] = useState<DialogError | null>(null);
  const [conflict, setConflict] = useState<Duplicate | null>(null);
  const [coverFailed, setCoverFailed] = useState(false);
  const requestRef = useRef(0);
  const fieldId = useId();

  function reset() {
    requestRef.current += 1;
    setUrl("");
    setSource("");
    setPreview(null);
    setTitle("");
    setSlug("");
    setSlugEdited(false);
    setAutoUpdate(true);
    setPending(null);
    setError(null);
    setConflict(null);
    setCoverFailed(false);
  }

  function handleOpenChange(next: boolean) {
    onOpenChange(next);
    if (!next) {
      reset();
    }
  }

  function backToInput() {
    requestRef.current += 1;
    setPreview(null);
    setTitle("");
    setSlug("");
    setSlugEdited(false);
    setAutoUpdate(true);
    setPending(null);
    setError(null);
    setConflict(null);
    setCoverFailed(false);
  }

  async function runPreview() {
    const normalized = httpUrl(url);
    if (!normalized) {
      setError({
        message:
          "Enter a full http(s) URL, such as https://www.royalroad.com/fiction/…",
      });
      return;
    }

    const requestId = ++requestRef.current;
    setPending("preview");
    setError(null);
    setConflict(null);
    try {
      const result = await previewNovel({
        url: normalized,
        source: source || undefined,
      });
      if (requestRef.current !== requestId) {
        return;
      }
      setPreview(result);
      setTitle(result.title);
      setSlug(result.slug || slugifyTitle(result.title));
      setSlugEdited(false);
      setAutoUpdate(true);
      setCoverFailed(false);
    } catch (caught) {
      if (requestRef.current !== requestId) {
        return;
      }
      setError({ message: messageFor(caught) });
    } finally {
      if (requestRef.current === requestId) {
        setPending(null);
      }
    }
  }

  function handlePreviewSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void runPreview();
  }

  async function handleAdd() {
    if (!preview || conflict) {
      return;
    }
    const cleanTitle = title.trim();
    const cleanSlug = slug.trim();
    if (!cleanTitle) {
      setError({ message: "Title cannot be blank." });
      return;
    }
    if (!isValidSlug(cleanSlug)) {
      setError({
        message:
          "Slug must use lowercase letters, numbers, and single hyphens.",
      });
      return;
    }

    const requestId = ++requestRef.current;
    setPending("add");
    setError(null);
    try {
      const novel = await addNovel({
        preview_token: preview.preview_token,
        title: cleanTitle === preview.title ? undefined : cleanTitle,
        slug: cleanSlug === preview.slug ? undefined : cleanSlug,
        auto_update: autoUpdate,
      });
      if (requestRef.current !== requestId) {
        return;
      }
      onAdded?.(novel);
      handleOpenChange(false);
    } catch (caught) {
      if (requestRef.current !== requestId) {
        return;
      }
      if (caught instanceof ApiError && caught.code === "not_found") {
        setPreview(null);
        setError({
          message:
            "This preview expired before the novel was added. Fetch a new preview and try again.",
        });
      } else if (caught instanceof ApiError && caught.code === "conflict") {
        setConflict({
          id: detailString(caught.details, "existing_novel_id") ?? "",
          title:
            detailString(caught.details, "existing_title") ?? preview.title,
          chapter_count: preview.duplicate?.chapter_count,
        });
      } else {
        setError({ message: messageFor(caught) });
      }
    } finally {
      if (requestRef.current === requestId) {
        setPending(null);
      }
    }
  }

  function handleTitleChange(value: string) {
    setTitle(value);
    if (!slugEdited) {
      setSlug(slugifyTitle(value));
    }
  }

  function handleSlugChange(value: string) {
    setSlugEdited(true);
    setSlug(value.toLowerCase());
  }

  function handleSlugBlur() {
    const trimmed = slug.trim();
    setSlug(isValidSlug(trimmed) ? trimmed : slugifyTitle(trimmed));
  }

  const detected = detectSourceFromUrl(url);
  const duplicate: Duplicate | null =
    conflict ?? preview?.duplicate ?? null;
  const slugTrimmed = slug.trim();
  const slugInvalid = !isValidSlug(slugTrimmed);
  const canAdd =
    Boolean(preview) &&
    !duplicate &&
    pending !== "add" &&
    title.trim().length > 0 &&
    !slugInvalid;

  return (
    <Dialog.Root open={open} onOpenChange={handleOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="dialog-overlay" />
        <Dialog.Content className="dialog-content add-dialog">
          <div className="dialog-heading">
            <div>
              <Dialog.Title className="dialog-title">Add a novel</Dialog.Title>
              <Dialog.Description className="dialog-description">
                Paste a Novelight, Fenrir Realm, or Royal Road URL to preview it
                before adding. Nothing is saved until you confirm.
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

          {error && (
            <div className="add-error" role="alert">
              <CircleAlert aria-hidden="true" />
              <p>{error.message}</p>
            </div>
          )}

          {preview ? (
            <>
              <div className="add-preview">
                <span className="add-preview-cover">
                  {preview.cover_url && !coverFailed ? (
                    <img
                      src={preview.cover_url}
                      alt=""
                      referrerPolicy="no-referrer"
                      onError={() => setCoverFailed(true)}
                    />
                  ) : (
                    <span
                      className={`novel-cover novel-cover--fallback novel-cover--${preview.source}`}
                      aria-hidden="true"
                    >
                      <span className="novel-cover-initials">
                        {titleInitials(title || preview.title)}
                      </span>
                    </span>
                  )}
                </span>

                <div className="add-preview-summary">
                  <div className="add-preview-heading">
                    <h3>{preview.title}</h3>
                    <span className={`badge badge--${preview.source}`}>
                      {sourceLabel(preview.source)}
                    </span>
                  </div>
                  <p className="add-preview-author">
                    {preview.author || "Unknown author"}
                  </p>
                  <dl className="add-facts">
                    <div>
                      <dt>Chapters</dt>
                      <dd>
                        {preview.chapter_count === null
                          ? "Unknown"
                          : preview.chapter_count.toLocaleString()}
                      </dd>
                    </div>
                    <div>
                      <dt>Language</dt>
                      <dd>{preview.language.toUpperCase()}</dd>
                    </div>
                  </dl>
                  {preview.description && (
                    <p className="add-description">{preview.description}</p>
                  )}
                </div>
              </div>

              <ul className="add-capabilities" aria-label="Source capabilities">
                {capabilityNotes(preview.capabilities).map((note) => (
                  <li key={note.label} data-supported={note.supported}>
                    {note.supported ? (
                      <Check aria-hidden="true" />
                    ) : (
                      <X aria-hidden="true" />
                    )}
                    {note.label}
                  </li>
                ))}
              </ul>

              {preview.capabilities.update_note && (
                <p className="preview-banner">
                  {preview.capabilities.update_note}
                </p>
              )}

              {duplicate && (
                <div className="add-warning" role="status">
                  <TriangleAlert aria-hidden="true" />
                  <div>
                    <strong>Already in your library</strong>
                    <p>
                      “{duplicate.title}”
                      {typeof duplicate.chapter_count === "number"
                        ? ` already has ${duplicate.chapter_count} ${pluralize(
                            duplicate.chapter_count,
                            "chapter",
                          )}`
                        : " is already saved"}{" "}
                      in your library. Duplicate copies and merging are planned
                      for a later release.
                    </p>
                    {duplicate.id && (
                      <Link
                        className="button-secondary add-warning-link"
                        to={`/novels/${duplicate.id}`}
                        onClick={() => handleOpenChange(false)}
                      >
                        Open existing novel
                      </Link>
                    )}
                  </div>
                </div>
              )}

              {!duplicate && (
                <>
                  <div className="add-fields">
                    <label className="add-field">
                      <span
                        className="add-field-label"
                        id={`${fieldId}-title`}
                      >
                        Title
                      </span>
                      <input
                        value={title}
                        onChange={(event) =>
                          handleTitleChange(event.target.value)
                        }
                        maxLength={500}
                        aria-labelledby={`${fieldId}-title`}
                        disabled={pending === "add"}
                      />
                    </label>
                    <label className="add-field">
                      <span
                        className="add-field-label"
                        id={`${fieldId}-slug`}
                      >
                        Slug
                      </span>
                      <input
                        value={slug}
                        onChange={(event) =>
                          handleSlugChange(event.target.value)
                        }
                        onBlur={handleSlugBlur}
                        maxLength={120}
                        spellCheck={false}
                        autoComplete="off"
                        aria-labelledby={`${fieldId}-slug`}
                        aria-invalid={slugInvalid}
                        aria-describedby={`${fieldId}-slug-hint`}
                        disabled={pending === "add"}
                      />
                      <small
                        id={`${fieldId}-slug-hint`}
                        className={
                          slugInvalid ? "field-error" : "add-field-hint"
                        }
                      >
                        {slugInvalid
                          ? "Use lowercase letters, numbers, and single hyphens."
                          : "Used in EPUB and downloaded file names."}
                      </small>
                    </label>
                  </div>

                  <label className="add-check">
                    <input
                      type="checkbox"
                      checked={autoUpdate}
                      onChange={(event) =>
                        setAutoUpdate(event.target.checked)
                      }
                      aria-label="Check for new chapters automatically"
                      disabled={pending === "add"}
                    />
                    <span>
                      <strong>Check for new chapters automatically</strong>
                      <small>
                        Runs roughly once a day while WNDownloader is open.
                      </small>
                    </span>
                  </label>
                </>
              )}

              <div className="dialog-actions">
                <button
                  type="button"
                  className="button-secondary"
                  onClick={backToInput}
                  disabled={pending === "add"}
                >
                  <ArrowLeft aria-hidden="true" />
                  Back
                </button>
                <button
                  type="button"
                  className="button-primary"
                  onClick={() => void handleAdd()}
                  disabled={!canAdd}
                >
                  {pending === "add" ? (
                    <>
                      <LoaderCircle className="spin" aria-hidden="true" />
                      Adding…
                    </>
                  ) : duplicate ? (
                    <>
                      <Check aria-hidden="true" />
                      Already in library
                    </>
                  ) : (
                    <>
                      <Plus aria-hidden="true" />
                      Add to library
                    </>
                  )}
                </button>
              </div>
            </>
          ) : (
            <form
              className="add-url-form"
              onSubmit={handlePreviewSubmit}
              noValidate
            >
              <label className="add-field">
                <span className="add-field-label" id={`${fieldId}-url`}>
                  Novel URL
                </span>
                <input
                  type="url"
                  name="url"
                  autoFocus
                  value={url}
                  onChange={(event) => setUrl(event.target.value)}
                  placeholder="https://www.royalroad.com/fiction/…"
                  disabled={pending !== null}
                  aria-labelledby={`${fieldId}-url`}
                  aria-describedby={`${fieldId}-url-hint`}
                  autoComplete="off"
                  spellCheck={false}
                />
              </label>

              <div className="add-url-row">
                <label className="add-field add-source-field">
                  <span className="add-field-label" id={`${fieldId}-source`}>
                    Source
                  </span>
                  <select
                    value={source}
                    onChange={(event) =>
                      setSource(event.target.value as LibrarySource | "")
                    }
                    aria-labelledby={`${fieldId}-source`}
                    disabled={pending !== null}
                  >
                    <option value="">
                      {detected
                        ? `Auto-detect (${sourceLabel(detected)})`
                        : "Auto-detect"}
                    </option>
                    {SOURCES.map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.label}
                      </option>
                    ))}
                  </select>
                </label>

                <button
                  type="submit"
                  className="button-primary add-preview-button"
                  disabled={pending !== null || url.trim().length === 0}
                >
                  {pending === "preview" ? (
                    <>
                      <LoaderCircle className="spin" aria-hidden="true" />
                      Fetching preview…
                    </>
                  ) : (
                    <>
                      <Search aria-hidden="true" />
                      Preview
                    </>
                  )}
                </button>
              </div>

              <p className="add-hint" id={`${fieldId}-url-hint`}>
                A preview fetches the metadata and chapter index once. Your
                library only changes after you review and add the novel.
              </p>
            </form>
          )}

          {!preview && (
            <div className="dialog-actions">
              <Dialog.Close asChild>
                <button type="button" className="button-secondary">
                  Cancel
                </button>
              </Dialog.Close>
            </div>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
