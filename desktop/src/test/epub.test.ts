import { describe, expect, it } from "vitest";

import { epubCopyName, isAbsolutePath, resolveLibraryPath } from "../lib/epub";

describe("epub path helpers", () => {
  it("joins library-relative EPUB paths to the library root", () => {
    expect(
      resolveLibraryPath(
        "C:\\Users\\Test\\Documents\\WNDownloader",
        "novels/abc/Book.epub",
      ),
    ).toBe(
      "C:\\Users\\Test\\Documents\\WNDownloader\\novels\\abc\\Book.epub",
    );
    expect(
      resolveLibraryPath(
        "C:/Users/Test/Documents/WNDownloader/",
        "novels\\abc\\Book.epub",
      ),
    ).toBe("C:/Users/Test/Documents/WNDownloader/novels/abc/Book.epub");
  });

  it("keeps absolute Windows paths unchanged", () => {
    const absolute = "D:\\Library\\novels\\abc\\Book.epub";
    expect(isAbsolutePath(absolute)).toBe(true);
    expect(resolveLibraryPath("C:\\Other", absolute)).toBe(absolute);
    expect(isAbsolutePath("\\\\server\\share\\Book.epub")).toBe(true);
    expect(isAbsolutePath("novels/abc/Book.epub")).toBe(false);
  });

  it("rejects blank and unresolved relative paths", () => {
    expect(resolveLibraryPath("C:\\Library", "  ")).toBeNull();
    expect(resolveLibraryPath(undefined, "novels/abc/Book.epub")).toBeNull();
  });

  it("builds a safe default Save dialog filename", () => {
    expect(epubCopyName("C:\\Library\\novels\\abc\\Book.epub")).toBe(
      "Book.epub",
    );
    expect(epubCopyName("C:\\Library\\novels\\abc\\Book")).toBe("Book.epub");
    expect(epubCopyName("C:\\Library\\novels\\abc\\")).toBe("novel.epub");
    expect(epubCopyName("")).toBe("novel.epub");
  });
});
