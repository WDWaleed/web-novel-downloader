export interface paths {
    "/api/events": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Stream Events
         * @description Stream service events as SSE, or return one JSON batch when polling.
         */
        get: operations["stream_events_api_events_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/health": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Health */
        get: operations["health_api_health_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/jobs": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Jobs
         * @description Return recent jobs, newest first, with optional filters.
         */
        get: operations["list_jobs_api_jobs_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/jobs/{job_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Job
         * @description Return one job with its recent persisted events.
         */
        get: operations["get_job_api_jobs__job_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/jobs/{job_id}/cancel": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Cancel Job
         * @description Request cooperative cancellation, or cancel a queued job immediately.
         */
        post: operations["cancel_job_api_jobs__job_id__cancel_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/jobs/{job_id}/retry": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Retry Job
         * @description Retry a job's failed chapters, or resume an interrupted/cancelled job.
         */
        post: operations["retry_job_api_jobs__job_id__retry_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/library": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Library
         * @description Return one paged, filtered library slice with status/source counts.
         */
        get: operations["list_library_api_library_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/novels": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Add Novel
         * @description Add a novel from a live preview token or a freshly fetched URL.
         */
        post: operations["add_novel_api_novels_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/novels/{novel_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Novel
         * @description Return one novel with chapter counts and source capabilities.
         */
        get: operations["get_novel_api_novels__novel_id__get"];
        put?: never;
        post?: never;
        /**
         * Delete Novel
         * @description Remove a novel row and optionally its library directory.
         */
        delete: operations["delete_novel_api_novels__novel_id__delete"];
        options?: never;
        head?: never;
        /**
         * Patch Novel
         * @description Update display, presentation, and auto-update settings.
         */
        patch: operations["patch_novel_api_novels__novel_id__patch"];
        trace?: never;
    };
    "/api/novels/{novel_id}/chapters": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Chapters
         * @description Return ordered chapter rows with optional state filters.
         */
        get: operations["list_chapters_api_novels__novel_id__chapters_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/novels/{novel_id}/check": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Enqueue Check
         * @description Enqueue an update check for one novel.
         */
        post: operations["enqueue_check_api_novels__novel_id__check_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/novels/{novel_id}/cover": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Download Cover
         * @description Stream the stored cover image when one exists.
         */
        get: operations["download_cover_api_novels__novel_id__cover_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/novels/{novel_id}/cover/local": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /**
         * Upload Local Cover
         * @description Store a user-uploaded cover as the highest-priority image.
         */
        put: operations["upload_local_cover_api_novels__novel_id__cover_local_put"];
        post?: never;
        /**
         * Delete Local Cover
         * @description Remove the local override and fall back to the source image.
         */
        delete: operations["delete_local_cover_api_novels__novel_id__cover_local_delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/novels/{novel_id}/cover/refresh": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Refresh Source Cover
         * @description Fetch the source cover now and keep a local override on top.
         */
        post: operations["refresh_source_cover_api_novels__novel_id__cover_refresh_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/novels/{novel_id}/css": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /**
         * Set Css Override
         * @description Store an EPUB stylesheet override for this novel.
         */
        put: operations["set_css_override_api_novels__novel_id__css_put"];
        post?: never;
        /**
         * Delete Css Override
         * @description Remove the EPUB stylesheet override and use the bundled stylesheet.
         */
        delete: operations["delete_css_override_api_novels__novel_id__css_delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/novels/{novel_id}/download": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Enqueue Download
         * @description Enqueue a selection download for one novel.
         */
        post: operations["enqueue_download_api_novels__novel_id__download_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/novels/{novel_id}/epub": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Download Epub
         * @description Stream the stored EPUB, honoring a single byte range.
         */
        get: operations["download_epub_api_novels__novel_id__epub_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/novels/{novel_id}/metadata": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Enqueue Metadata
         * @description Enqueue a metadata and cover refresh for one novel.
         */
        post: operations["enqueue_metadata_api_novels__novel_id__metadata_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/novels/{novel_id}/rebuild": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Enqueue Rebuild
         * @description Enqueue an EPUB rebuild for one novel.
         */
        post: operations["enqueue_rebuild_api_novels__novel_id__rebuild_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/novels/{novel_id}/retry": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Enqueue Retry
         * @description Enqueue a targeted retry for failed chapters of one novel.
         */
        post: operations["enqueue_retry_api_novels__novel_id__retry_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/novels/{novel_id}/update": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Enqueue Update
         * @description Enqueue a new-chapter update for one novel.
         */
        post: operations["enqueue_update_api_novels__novel_id__update_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/novels/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Preview Novel
         * @description Fetch metadata and the index without saving anything.
         */
        post: operations["preview_novel_api_novels_preview_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/profiles": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Profiles
         * @description Return every source's profile path, existence, and browser state.
         */
        get: operations["list_profiles_api_profiles_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/profiles/{source}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Profile
         * @description Return one source's browser profile state.
         */
        get: operations["get_profile_api_profiles__source__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/profiles/{source}/close": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Close Profile Browser
         * @description Close the source's visible browser, if one is open.
         */
        post: operations["close_profile_browser_api_profiles__source__close_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/profiles/{source}/open": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Open Profile Browser
         * @description Open the source's visible persistent browser at its login page.
         */
        post: operations["open_profile_browser_api_profiles__source__open_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/profiles/{source}/reset": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Reset Profile
         * @description Delete one source's profile after explicit confirmation.
         */
        post: operations["reset_profile_api_profiles__source__reset_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/profiles/{source}/test": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Test Profile
         * @description Probe the source page with this profile and report the outcome.
         */
        post: operations["test_profile_api_profiles__source__test_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/settings": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Read Settings
         * @description Return every persisted setting as one JSON object.
         */
        get: operations["read_settings_api_settings_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /**
         * Patch Settings
         * @description Merge one or more JSON settings and return the new set.
         */
        patch: operations["patch_settings_api_settings_patch"];
        trace?: never;
    };
    "/api/system/browsers/chromium/install": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Install Chromium
         * @description Start the pinned Playwright Chromium install and verify its revision.
         */
        post: operations["install_chromium_api_system_browsers_chromium_install_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/system/diagnostics": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Read Diagnostics
         * @description Report Pandoc and browser availability for runtime settings.
         */
        get: operations["read_diagnostics_api_system_diagnostics_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/system/paths": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Read Paths
         * @description Return display paths without creating anything.
         */
        get: operations["read_paths_api_system_paths_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/system/shutdown": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Shutdown */
        post: operations["shutdown_api_system_shutdown_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
}
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        /** AddNovelRequest */
        AddNovelRequest: {
            /**
             * Auto Apply Updates
             * @default false
             */
            auto_apply_updates: boolean;
            /**
             * Auto Update
             * @default true
             */
            auto_update: boolean;
            /**
             * Check Interval Minutes
             * @default 1440
             */
            check_interval_minutes: number;
            /** Preview Token */
            preview_token?: string | null;
            /** Slug */
            slug?: string | null;
            /** Source */
            source?: string | null;
            /** Title */
            title?: string | null;
            /** Url */
            url?: string | null;
        };
        /** BrowserChannelOut */
        BrowserChannelOut: {
            /** Available */
            available: boolean;
            /** Path */
            path?: string | null;
        };
        /** BrowserDiagnosticsOut */
        BrowserDiagnosticsOut: {
            /** Channels */
            channels: string[];
            chrome: components["schemas"]["BrowserChannelOut"];
            chromium: components["schemas"]["ChromiumDiagnosticsOut"];
            edge: components["schemas"]["BrowserChannelOut"];
            /** Needs Chromium */
            needs_chromium: boolean;
            /** Ready */
            ready: boolean;
            /** Selected Channel */
            selected_channel?: string | null;
        };
        /** CapabilitiesOut */
        CapabilitiesOut: {
            /** Has Index */
            has_index: boolean;
            /** Has Stable Ids */
            has_stable_ids: boolean;
            /** Supports Build Only */
            supports_build_only: boolean;
            /** Supports Diff Update */
            supports_diff_update: boolean;
            /** Supports List Only */
            supports_list_only: boolean;
            /** Update Note */
            update_note?: string | null;
        };
        /** ChapterListOut */
        ChapterListOut: {
            /** Counts */
            counts: {
                [key: string]: number;
            };
            /** Items */
            items: components["schemas"]["ChapterOut"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** ChapterOut */
        ChapterOut: {
            /** Byte Size */
            byte_size: number | null;
            /** Chapter Number */
            chapter_number: string;
            /** Content Hash */
            content_hash: string | null;
            /** Downloaded At */
            downloaded_at: string | null;
            /** Error */
            error: string | null;
            /** File Path */
            file_path: string | null;
            /** Id */
            id: number;
            /** Is Locked */
            is_locked: boolean;
            /** Novel Id */
            novel_id: string;
            /** Ordinal */
            ordinal: number;
            /** Source Chapter Id */
            source_chapter_id: string;
            /** Source Url */
            source_url: string;
            /** State */
            state: string;
            /** Title */
            title: string;
            /** Volume */
            volume: number;
        };
        /** ChromiumDiagnosticsOut */
        ChromiumDiagnosticsOut: {
            /** Browsers Dir */
            browsers_dir?: string | null;
            /** Expected Revision */
            expected_revision?: string | null;
            install: components["schemas"]["ChromiumInstallOut"];
            /** Installed */
            installed: boolean;
            /** Installed Revision */
            installed_revision?: string | null;
            /**
             * Mismatch
             * @default false
             */
            mismatch: boolean;
            /** Path */
            path?: string | null;
        };
        /** ChromiumInstallOut */
        ChromiumInstallOut: {
            /** Error */
            error?: string | null;
            /** Expected Revision */
            expected_revision?: string | null;
            /** Finished At */
            finished_at?: string | null;
            /** Installed Revision */
            installed_revision?: string | null;
            /** Message */
            message?: string | null;
            /** Started At */
            started_at?: string | null;
            /** State */
            state: string;
        };
        /** CssOverrideIn */
        CssOverrideIn: {
            /** Content */
            content: string;
        };
        /** DeleteNovelOut */
        DeleteNovelOut: {
            /** Deleted */
            deleted: boolean;
            /** Files Deleted */
            files_deleted: boolean;
            /** Novel Id */
            novel_id: string;
        };
        /** DiagnosticsOut */
        DiagnosticsOut: {
            browser: components["schemas"]["BrowserDiagnosticsOut"];
            /** Epub Available */
            epub_available: boolean;
            pandoc: components["schemas"]["PandocDiagnosticsOut"];
        };
        /** DownloadRequest */
        DownloadRequest: {
            /**
             * Build
             * @default true
             */
            build: boolean;
            /**
             * Force
             * @default false
             */
            force: boolean;
            /**
             * Include Locked
             * @default false
             */
            include_locked: boolean;
            /** Max Chapters */
            max_chapters?: number | null;
            /**
             * Start
             * @default 1
             */
            start: number;
            /** Volumes */
            volumes?: number[] | null;
        };
        /**
         * DuplicateNovelOut
         * @description Compact reference to the library entry that already owns this source.
         */
        DuplicateNovelOut: {
            /** Author */
            author: string;
            /** Chapter Count */
            chapter_count: number | null;
            /** Id */
            id: string;
            /** Title */
            title: string;
        };
        /** EventListOut */
        EventListOut: {
            /** Events */
            events: components["schemas"]["EventOut"][];
            /** Last Id */
            last_id: number;
        };
        /** EventOut */
        EventOut: {
            /** Data */
            data: {
                [key: string]: unknown;
            };
            /** Id */
            id: number;
            /** Job Id */
            job_id: string | null;
            /** Novel Id */
            novel_id: string | null;
            /** Ts */
            ts: string;
            /** Type */
            type: string;
        };
        /** HTTPValidationError */
        HTTPValidationError: {
            /** Detail */
            detail?: components["schemas"]["ValidationError"][];
        };
        /** JobDetailOut */
        JobDetailOut: {
            /** Cancel Requested */
            cancel_requested: boolean;
            /** Completed */
            completed: number;
            /** Created At */
            created_at: string;
            /** Error */
            error: {
                [key: string]: unknown;
            } | null;
            /** Events */
            events: components["schemas"]["JobEventOut"][];
            /** Finished At */
            finished_at: string | null;
            /** Id */
            id: string;
            /** Message */
            message: string | null;
            /** Novel Id */
            novel_id: string | null;
            /** Payload */
            payload: {
                [key: string]: unknown;
            };
            /** Priority */
            priority: number;
            /** Progress */
            progress: number;
            /** Result */
            result: {
                [key: string]: unknown;
            } | null;
            /** Started At */
            started_at: string | null;
            /** Status */
            status: string;
            /** Total */
            total: number;
            /** Type */
            type: string;
        };
        /** JobEventOut */
        JobEventOut: {
            /** Data */
            data: {
                [key: string]: unknown;
            };
            /** Id */
            id: number;
            /** Level */
            level: string;
            /** Message */
            message: string;
            /** Ts */
            ts: string;
        };
        /** JobListOut */
        JobListOut: {
            /** Items */
            items: components["schemas"]["JobOut"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** JobOut */
        JobOut: {
            /** Cancel Requested */
            cancel_requested: boolean;
            /** Completed */
            completed: number;
            /** Created At */
            created_at: string;
            /** Error */
            error: {
                [key: string]: unknown;
            } | null;
            /** Finished At */
            finished_at: string | null;
            /** Id */
            id: string;
            /** Message */
            message: string | null;
            /** Novel Id */
            novel_id: string | null;
            /** Payload */
            payload: {
                [key: string]: unknown;
            };
            /** Priority */
            priority: number;
            /** Progress */
            progress: number;
            /** Result */
            result: {
                [key: string]: unknown;
            } | null;
            /** Started At */
            started_at: string | null;
            /** Status */
            status: string;
            /** Total */
            total: number;
            /** Type */
            type: string;
        };
        /** LibraryOut */
        LibraryOut: {
            /** Counts */
            counts: {
                [key: string]: number;
            };
            /** Items */
            items: components["schemas"]["NovelOut"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Sources */
            sources: {
                [key: string]: number;
            };
            /** Total */
            total: number;
        };
        /** NovelOut */
        NovelOut: {
            /** Author */
            author: string;
            /** Auto Apply Updates */
            auto_apply_updates: boolean;
            /** Auto Update */
            auto_update: boolean;
            capabilities?: components["schemas"]["CapabilitiesOut"] | null;
            /** Chapter Count */
            chapter_count: number | null;
            /** Check Interval Minutes */
            check_interval_minutes: number;
            /** Counts */
            counts: {
                [key: string]: number;
            };
            /** Cover Origin */
            cover_origin: ("local" | "source") | null;
            /** Cover Path */
            cover_path: string | null;
            /** Cover Url */
            cover_url: string | null;
            /** Created At */
            created_at: string;
            /** Css Path */
            css_path: string | null;
            /** Description */
            description: string;
            /** Epub Chapter Count */
            epub_chapter_count: number | null;
            /** Epub Filename */
            epub_filename: string | null;
            /** Epub Path */
            epub_path: string | null;
            /** Epub Size Bytes */
            epub_size_bytes: number | null;
            /** Epub Updated At */
            epub_updated_at: string | null;
            /** Export Formats */
            export_formats: string;
            /** Export Mode */
            export_mode: string;
            /** Id */
            id: string;
            /** Language */
            language: string;
            /** Last Checked At */
            last_checked_at: string | null;
            /** Last Update Result */
            last_update_result: {
                [key: string]: unknown;
            } | null;
            /** Metadata */
            metadata: {
                [key: string]: unknown;
            };
            /** Next Check At */
            next_check_at: string | null;
            /** Slug */
            slug: string;
            /** Source */
            source: string;
            /** Source Novel Id */
            source_novel_id: string;
            /** Source Url */
            source_url: string;
            /** Status */
            status: string;
            /** Title */
            title: string;
            /** Updated At */
            updated_at: string;
        };
        /** NovelPatch */
        NovelPatch: {
            /** Author */
            author?: string | null;
            /** Auto Apply Updates */
            auto_apply_updates?: boolean | null;
            /** Auto Update */
            auto_update?: boolean | null;
            /** Check Interval Minutes */
            check_interval_minutes?: number | null;
            /** Cover Url */
            cover_url?: string | null;
            /** Description */
            description?: string | null;
            /** Epub Filename */
            epub_filename?: string | null;
            /** Language */
            language?: string | null;
            /** Title */
            title?: string | null;
        };
        /** NovelPreviewOut */
        NovelPreviewOut: {
            /** Author */
            author: string;
            capabilities: components["schemas"]["CapabilitiesOut"];
            /** Chapter Count */
            chapter_count: number | null;
            /** Cover Url */
            cover_url: string | null;
            /** Description */
            description: string;
            duplicate?: components["schemas"]["DuplicateNovelOut"] | null;
            /** Expires At */
            expires_at: string;
            /** Language */
            language: string;
            /** Preview Token */
            preview_token: string;
            /** Slug */
            slug: string;
            /** Source */
            source: string;
            /** Source Novel Id */
            source_novel_id: string;
            /** Source Url */
            source_url: string;
            /** Title */
            title: string;
        };
        /** PandocDiagnosticsOut */
        PandocDiagnosticsOut: {
            /** Available */
            available: boolean;
            /** Bundled Version */
            bundled_version?: string | null;
            /** Error */
            error?: string | null;
            /** Expected Major */
            expected_major: number;
            /** Path */
            path?: string | null;
            /** Source */
            source?: string | null;
            /** Version */
            version?: string | null;
        };
        /** PathsOut */
        PathsOut: {
            /** Data Dir */
            data_dir: string;
            /** Database Path */
            database_path: string;
            /** Library Root */
            library_root: string;
            /** Log Dir */
            log_dir: string;
            /** Novels Root */
            novels_root: string;
            /** Resources Dir */
            resources_dir: string;
            /** Styles Path */
            styles_path: string;
        };
        /** PreviewRequest */
        PreviewRequest: {
            /** Source */
            source?: string | null;
            /** Url */
            url: string;
        };
        /** ProfileOut */
        ProfileOut: {
            /**
             * Browser Open
             * @default false
             */
            browser_open: boolean;
            /** Browser State */
            browser_state?: string | null;
            /** Browser Url */
            browser_url?: string | null;
            /** Error */
            error?: string | null;
            /**
             * Exists
             * @default false
             */
            exists: boolean;
            /** Login Url */
            login_url?: string | null;
            /** Opened At */
            opened_at?: string | null;
            /** Path */
            path?: string | null;
            /** Source */
            source: string;
            /** Supports Profile */
            supports_profile: boolean;
            /** Timeout Seconds */
            timeout_seconds?: number | null;
        };
        /** ProfileResetOut */
        ProfileResetOut: {
            /** Exists */
            exists: boolean;
            /** Path */
            path: string;
            /** Removed */
            removed: boolean;
            /** Source */
            source: string;
        };
        /** ProfileResetRequest */
        ProfileResetRequest: {
            /**
             * Confirm
             * @default false
             */
            confirm: boolean;
        };
        /** ProfilesOut */
        ProfilesOut: {
            /** Profiles */
            profiles: components["schemas"]["ProfileOut"][];
        };
        /** ProfileTestOut */
        ProfileTestOut: {
            /** Checked At */
            checked_at: string;
            /** Message */
            message: string;
            /** Ok */
            ok: boolean;
            /** Path */
            path: string;
            /** Source */
            source: string;
            /** Status */
            status: string;
        };
        /** RebuildRequest */
        RebuildRequest: {
            /**
             * Build
             * @default true
             */
            build: boolean;
            /** Current Remote Only */
            current_remote_only?: boolean | null;
            /** End */
            end?: number | null;
            /** Start */
            start?: number | null;
            /** State */
            state?: ("all" | "complete" | "removed") | null;
        };
        /** RetryRequest */
        RetryRequest: {
            /** Build */
            build?: boolean | null;
            /** Chapter Ids */
            chapter_ids?: string[] | null;
        };
        /** UpdateRequest */
        UpdateRequest: {
            /**
             * Build
             * @default true
             */
            build: boolean;
        };
        /** ValidationError */
        ValidationError: {
            /** Context */
            ctx?: Record<string, never>;
            /** Input */
            input?: unknown;
            /** Location */
            loc: (string | number)[];
            /** Message */
            msg: string;
            /** Error Type */
            type: string;
        };
    };
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export interface operations {
    stream_events_api_events_get: {
        parameters: {
            query?: {
                after_id?: number;
                once?: boolean;
                poll?: boolean;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description SSE stream, or one JSON batch when poll=true. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["EventListOut"];
                    "text/event-stream": string;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    health_api_health_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        [key: string]: string;
                    };
                };
            };
        };
    };
    list_jobs_api_jobs_get: {
        parameters: {
            query?: {
                limit?: number;
                novel_id?: string | null;
                offset?: number;
                status?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["JobListOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_job_api_jobs__job_id__get: {
        parameters: {
            query?: {
                after_id?: number;
                limit?: number;
            };
            header?: never;
            path: {
                job_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["JobDetailOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    cancel_job_api_jobs__job_id__cancel_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                job_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["JobOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    retry_job_api_jobs__job_id__retry_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                job_id: string;
            };
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["RetryRequest"] | null;
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["JobOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_library_api_library_get: {
        parameters: {
            query?: {
                limit?: number;
                offset?: number;
                q?: string | null;
                sort?: string;
                source?: string | null;
                status?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LibraryOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    add_novel_api_novels_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AddNovelRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["NovelOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_novel_api_novels__novel_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                novel_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["NovelOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_novel_api_novels__novel_id__delete: {
        parameters: {
            query?: {
                delete_files?: boolean;
            };
            header?: never;
            path: {
                novel_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DeleteNovelOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    patch_novel_api_novels__novel_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                novel_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["NovelPatch"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["NovelOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_chapters_api_novels__novel_id__chapters_get: {
        parameters: {
            query?: {
                limit?: number;
                offset?: number;
                state?: string[] | null;
            };
            header?: never;
            path: {
                novel_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ChapterListOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    enqueue_check_api_novels__novel_id__check_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                novel_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["JobOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    download_cover_api_novels__novel_id__cover_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                novel_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    upload_local_cover_api_novels__novel_id__cover_local_put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                novel_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["NovelOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_local_cover_api_novels__novel_id__cover_local_delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                novel_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["NovelOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    refresh_source_cover_api_novels__novel_id__cover_refresh_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                novel_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["NovelOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    set_css_override_api_novels__novel_id__css_put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                novel_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CssOverrideIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["NovelOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_css_override_api_novels__novel_id__css_delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                novel_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["NovelOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    enqueue_download_api_novels__novel_id__download_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                novel_id: string;
            };
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["DownloadRequest"] | null;
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["JobOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    download_epub_api_novels__novel_id__epub_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                novel_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    enqueue_metadata_api_novels__novel_id__metadata_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                novel_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["JobOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    enqueue_rebuild_api_novels__novel_id__rebuild_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                novel_id: string;
            };
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["RebuildRequest"] | null;
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["JobOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    enqueue_retry_api_novels__novel_id__retry_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                novel_id: string;
            };
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["RetryRequest"] | null;
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["JobOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    enqueue_update_api_novels__novel_id__update_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                novel_id: string;
            };
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["UpdateRequest"] | null;
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["JobOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    preview_novel_api_novels_preview_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PreviewRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["NovelPreviewOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_profiles_api_profiles_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProfilesOut"];
                };
            };
        };
    };
    get_profile_api_profiles__source__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                source: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProfileOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    close_profile_browser_api_profiles__source__close_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                source: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProfileOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    open_profile_browser_api_profiles__source__open_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                source: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProfileOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    reset_profile_api_profiles__source__reset_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                source: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ProfileResetRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProfileResetOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    test_profile_api_profiles__source__test_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                source: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProfileTestOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    read_settings_api_settings_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        [key: string]: unknown;
                    };
                };
            };
        };
    };
    patch_settings_api_settings_patch: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": {
                    [key: string]: unknown;
                };
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        [key: string]: unknown;
                    };
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    install_chromium_api_system_browsers_chromium_install_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ChromiumInstallOut"];
                };
            };
        };
    };
    read_diagnostics_api_system_diagnostics_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DiagnosticsOut"];
                };
            };
        };
    };
    read_paths_api_system_paths_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PathsOut"];
                };
            };
        };
    };
    shutdown_api_system_shutdown_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        [key: string]: string;
                    };
                };
            };
        };
    };
}
