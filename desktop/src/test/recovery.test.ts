import { describe, expect, it } from "vitest";

import {
  isChallengeError,
  jobErrorFor,
  parseJobDiagnostics,
  parseJobError,
} from "../lib/job-error";
import {
  challengeForJob,
  diagnosticsForJob,
  failedChapterIdsForJob,
  retryActionForJob,
  retryActionLabel,
} from "../lib/recovery";

const DIAGNOSTICS = {
  job_id: "job-1",
  source: "novelight",
  url: "https://novelight.net/novel/42/chapter/2",
  code: "challenge_required",
  log_path: "C:\\Users\\Test\\AppData\\Local\\WNDownloader\\logs\\service.log",
};

describe("recovery helpers", () => {
  it("parses only allowlisted diagnostics and never extra secrets or prose", () => {
    const parsed = parseJobDiagnostics({
      ...DIAGNOSTICS,
      cookie: "session=secret",
      prose: "Chapter prose that must never be displayed.",
      response_body: "<html>private</html>",
    });
    expect(parsed).toEqual({
      jobId: "job-1",
      source: "novelight",
      url: "https://novelight.net/novel/42/chapter/2",
      code: "challenge_required",
      logPath:
        "C:\\Users\\Test\\AppData\\Local\\WNDownloader\\logs\\service.log",
    });
    expect(Object.keys(parsed ?? {})).toEqual([
      "jobId",
      "source",
      "url",
      "code",
      "logPath",
    ]);
    expect(parseJobDiagnostics({ cookie: "secret" })).toBeNull();
  });

  it("parses job errors with chapter details and challenge codes", () => {
    const error = parseJobError({
      code: "challenge_required",
      message: "The source requires browser verification.",
      retryable: true,
      details: {
        chapter_id: "ch-2",
        ordinal: 2,
        title: "Chapter 2",
        diagnostics: DIAGNOSTICS,
      },
    });
    expect(error).toMatchObject({
      code: "challenge_required",
      message: "The source requires browser verification.",
      retryable: true,
      chapterId: "ch-2",
      chapterOrdinal: 2,
      chapterTitle: "Chapter 2",
    });
    expect(error?.diagnostics?.code).toBe("challenge_required");
    expect(isChallengeError(error)).toBe(true);

    const fromEvent = jobErrorFor({
      error: null,
      lastEvent: {
        name: "job_failed",
        data: {
          error: {
            code: "job_interrupted",
            message: "interrupted by service restart",
            retryable: true,
          },
        },
      },
    });
    expect(fromEvent?.code).toBe("job_interrupted");
    expect(isChallengeError(fromEvent)).toBe(false);
  });

  it("extracts only explicit failed chapter IDs from a partial result", () => {
    const result = {
      failed_chapters: [
        { chapter_id: "ch-5", ordinal: 5, title: "Five" },
        { chapter_id: " ch-5 ", ordinal: 5, title: "Five duplicate" },
        { ordinal: 6, title: "Missing id" },
        { chapter_id: "ch-7", ordinal: 7, title: "Seven" },
      ],
    };
    expect(failedChapterIdsForJob({ result })).toEqual(["ch-5", "ch-7"]);
  });

  it("chooses targeted retry, resume, or retry actions per job state", () => {
    expect(
      retryActionForJob({ status: "partial", novel_id: "novel-1" }),
    ).toBe("retry-failed");
    expect(
      retryActionForJob({ status: "cancelled", novel_id: "novel-1" }),
    ).toBe("resume");
    expect(
      retryActionForJob({
        status: "failed",
        novel_id: "novel-1",
        error: {
          code: "job_interrupted",
          message: "interrupted by service restart",
          retryable: true,
        },
      }),
    ).toBe("resume");
    expect(
      retryActionForJob({
        status: "failed",
        novel_id: "novel-1",
        error: { code: "network_error", message: "reset", retryable: true },
      }),
    ).toBe("retry");
    expect(
      retryActionForJob({ status: "succeeded", novel_id: "novel-1" }),
    ).toBeNull();
    expect(
      retryActionForJob({ status: "failed", novel_id: null }),
    ).toBeNull();
    expect(retryActionLabel("retry-failed")).toBe("Retry failed");
    expect(retryActionLabel("resume")).toBe("Resume");
    expect(retryActionLabel("retry")).toBe("Retry");
  });

  it("finds challenge errors and diagnostics from job errors or failed chapters", () => {
    const challenge = {
      status: "failed",
      novel_id: "novel-1",
      error: {
        code: "challenge_required",
        message: "Browser verification required.",
        retryable: true,
        details: { diagnostics: DIAGNOSTICS },
      },
    };
    expect(challengeForJob(challenge)?.code).toBe("challenge_required");
    expect(diagnosticsForJob(challenge)?.jobId).toBe("job-1");

    const partial = {
      status: "partial",
      novel_id: "novel-1",
      result: {
        failed_chapters: [
          {
            chapter_id: "ch-2",
            ordinal: 2,
            title: "Two",
            error: {
              code: "source_error",
              message: "timed out",
              details: { diagnostics: DIAGNOSTICS },
            },
          },
        ],
      },
    };
    expect(diagnosticsForJob(partial)?.url).toBe(DIAGNOSTICS.url);
    expect(challengeForJob(partial)).toBeNull();
  });
});
