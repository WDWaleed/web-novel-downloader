import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { getNovelCover, queryKeys } from "../api/queries";
import type { Novel } from "../api/types";

type CoverNovel = Pick<Novel, "id" | "title" | "source" | "cover_path">;

function initials(title: string): string {
  const words = title.trim().split(/\s+/).filter(Boolean);
  return (
    words
      .slice(0, 2)
      .map((word) => word[0]?.toUpperCase())
      .join("") || "?"
  );
}

/**
 * Show the locally stored cover when one exists. The image is fetched through
 * the authenticated API as a blob, so the webview never reads the library
 * directory directly. A typographic fallback keeps the shelf scannable while a
 * novel still has no cover.
 */
export function NovelCover({
  novel,
  className = "",
}: {
  novel: CoverNovel;
  className?: string;
}) {
  const cover = useQuery({
    queryKey: queryKeys.cover(novel.id, novel.cover_path),
    queryFn: ({ signal }) => getNovelCover(novel.id, signal),
    enabled: Boolean(novel.cover_path),
    gcTime: Infinity,
    staleTime: Infinity,
    retry: false,
  });
  const [objectUrl, setObjectUrl] = useState<string | null>(null);

  useEffect(() => {
    if (!cover.data) {
      setObjectUrl(null);
      return;
    }
    const url = URL.createObjectURL(cover.data);
    setObjectUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [cover.data]);

  return (
    <span className={`novel-cover-frame ${className}`.trim()}>
      {objectUrl ? (
        <img className="novel-cover" src={objectUrl} alt="" />
      ) : (
        <span
          className={`novel-cover novel-cover--fallback novel-cover--${novel.source}`}
          aria-hidden="true"
        >
          <span className="novel-cover-initials">{initials(novel.title)}</span>
        </span>
      )}
    </span>
  );
}
