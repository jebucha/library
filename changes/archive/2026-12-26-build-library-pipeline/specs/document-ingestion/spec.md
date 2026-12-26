# Spec Delta: document-ingestion

## Purpose

Turns the PDF and EPUB files of a library folder into a searchable SQLite database.

## ADDED Requirements

### Requirement: Find supported documents
The system SHALL import every `.pdf` and `.epub` file under the source folder, matching extensions without regard to case, and SHALL NOT write to the source folder.

#### Scenario: Mixed folder
- **WHEN** the source holds PDF, EPUB, HTML and archive files in nested folders
- **THEN** only the PDF and EPUB files are imported, and the run report counts the skipped files by extension

**Test Requirement**
- **ID:** T-DOCUMENT-INGESTION-001
- **File:** tests/test_discover.py::test_only_supported_files
- **Command:** `uv run --frozen pytest tests/test_discover.py::test_only_supported_files`
- **Pass:** exit code 0

#### Scenario: Source unavailable
- **WHEN** the source folder is missing or holds no supported files
- **THEN** the command exits non-zero with a clear message and the database is unchanged

**Test Requirement**
- **ID:** T-DOCUMENT-INGESTION-002
- **File:** tests/test_discover.py::test_missing_or_empty_source
- **Command:** `uv run --frozen pytest tests/test_discover.py::test_missing_or_empty_source`
- **Pass:** exit code 0

#### Scenario: Source stays unchanged
- **WHEN** an import finishes
- **THEN** the names, sizes, modification times and contents of the source files are the same as before

**Test Requirement**
- **ID:** T-DOCUMENT-INGESTION-018
- **File:** tests/test_ingest.py::test_source_unchanged
- **Command:** `uv run --frozen pytest tests/test_ingest.py::test_source_unchanged`
- **Pass:** exit code 0

#### Scenario: Dry run
- **WHEN** `ingest --dry-run` runs on a new source
- **THEN** the files to import are listed and no database is created

**Test Requirement**
- **ID:** T-DOCUMENT-INGESTION-019
- **File:** tests/test_ingest.py::test_dry_run
- **Command:** `uv run --frozen pytest tests/test_ingest.py::test_dry_run`
- **Pass:** exit code 0

#### Scenario: Symlink out of the source
- **WHEN** the source holds a symlink to a PDF outside it
- **THEN** the linked file is not imported

**Test Requirement**
- **ID:** T-DOCUMENT-INGESTION-020
- **File:** tests/test_discover.py::test_symlink_outside_source
- **Command:** `uv run --frozen pytest tests/test_discover.py::test_symlink_outside_source`
- **Pass:** exit code 0

#### Scenario: EPUB stored as a folder
- **WHEN** the source holds a folder named `*.epub` with `META-INF/container.xml` inside
- **THEN** it is imported as one EPUB, and files inside it are not imported separately

**Test Requirement**
- **ID:** T-DOCUMENT-INGESTION-024
- **File:** tests/test_discover.py::test_epub_folder_is_one_book
- **Command:** `uv run --frozen pytest tests/test_discover.py::test_epub_folder_is_one_book`
- **Pass:** exit code 0

### Requirement: Store duplicates once
The system SHALL store files with identical content as one document that lists every path.

#### Scenario: Two identical files
- **WHEN** two paths hold the same bytes
- **THEN** one document exists with both paths and is converted once

**Test Requirement**
- **ID:** T-DOCUMENT-INGESTION-003
- **File:** tests/test_ingest.py::test_duplicate_files
- **Command:** `uv run --frozen pytest tests/test_ingest.py::test_duplicate_files`
- **Pass:** exit code 0

### Requirement: Keep page and section positions
The system SHALL store PDF text by 1-based page number and EPUB text by 1-based section number, with tables as Markdown.

#### Scenario: PDF pages
- **WHEN** a three-page PDF with a different phrase and a table is imported
- **THEN** each phrase is stored under its own page number and the table is stored as a Markdown table

**Test Requirement**
- **ID:** T-DOCUMENT-INGESTION-004
- **File:** tests/test_docling.py::test_pdf_pages_and_table
- **Command:** `uv run --frozen pytest tests/test_docling.py::test_pdf_pages_and_table -m docling`
- **Pass:** exit code 0

#### Scenario: EPUB sections
- **WHEN** an EPUB with two chapters is imported
- **THEN** each chapter is stored under its own section number and heading

**Test Requirement**
- **ID:** T-DOCUMENT-INGESTION-005
- **File:** tests/test_docling.py::test_epub_sections
- **Command:** `uv run --frozen pytest tests/test_docling.py::test_epub_sections -m docling`
- **Pass:** exit code 0

### Requirement: Run OCR only where needed
The system SHALL run OCR only on PDF pages with fewer than 50 non-space characters in their text layer.

#### Scenario: Scanned page among text pages
- **WHEN** a PDF has one image-only page and one page with a text layer
- **THEN** only the image-only page goes through OCR and its words are stored under its page number

**Test Requirement**
- **ID:** T-DOCUMENT-INGESTION-006
- **File:** tests/test_docling.py::test_ocr_only_scanned_page
- **Command:** `uv run --frozen pytest tests/test_docling.py::test_ocr_only_scanned_page -m docling`
- **Pass:** exit code 0

### Requirement: Create stable passages
The system SHALL split text into passages of at most 1,500 characters that never cross a page or section, each with an ID that depends only on file content, position and order.

#### Scenario: Same file imported twice
- **WHEN** the same file is imported into two empty databases
- **THEN** both hold the same passage IDs and text, and no passage exceeds the limit

**Test Requirement**
- **ID:** T-DOCUMENT-INGESTION-007
- **File:** tests/test_chunk.py::test_stable_bounded_passages
- **Command:** `uv run --frozen pytest tests/test_chunk.py::test_stable_bounded_passages`
- **Pass:** exit code 0

#### Scenario: Long line
- **WHEN** a page holds one 5,000-character line without spaces
- **THEN** it is stored as passages of at most 1,500 characters with no text lost

**Test Requirement**
- **ID:** T-DOCUMENT-INGESTION-021
- **File:** tests/test_chunk.py::test_long_line
- **Command:** `uv run --frozen pytest tests/test_chunk.py::test_long_line`
- **Pass:** exit code 0

### Requirement: Skip and resume
The system SHALL skip unchanged files whose document is `complete`, `partial` or `failed`, SHALL retry `partial` and `failed` ones when `--retry-failed` is given, and SHALL resume an interrupted document after its last finished batch.

#### Scenario: Nothing changed
- **WHEN** the import runs again on an unchanged source
- **THEN** no file is converted

**Test Requirement**
- **ID:** T-DOCUMENT-INGESTION-008
- **File:** tests/test_ingest.py::test_rerun_skips_unchanged
- **Command:** `uv run --frozen pytest tests/test_ingest.py::test_rerun_skips_unchanged`
- **Pass:** exit code 0

#### Scenario: Interrupted import
- **WHEN** a run stops after the first of three batches and is started again
- **THEN** only the remaining two batches are converted and no page is stored twice

**Test Requirement**
- **ID:** T-DOCUMENT-INGESTION-009
- **File:** tests/test_ingest.py::test_resume_after_interrupt
- **Command:** `uv run --frozen pytest tests/test_ingest.py::test_resume_after_interrupt`
- **Pass:** exit code 0

#### Scenario: Second importer
- **WHEN** `ingest` or `prune --yes` starts while an import is running on the same database
- **THEN** the second command exits non-zero, says that an import is already running, and changes nothing

**Test Requirement**
- **ID:** T-DOCUMENT-INGESTION-010
- **File:** tests/test_ingest.py::test_single_importer
- **Command:** `uv run --frozen pytest tests/test_ingest.py::test_single_importer`
- **Pass:** exit code 0

#### Scenario: Retry failed files
- **WHEN** a failed file is unchanged and `ingest` runs without and then with `--retry-failed`
- **THEN** the first run skips it and the second converts it again

**Test Requirement**
- **ID:** T-DOCUMENT-INGESTION-022
- **File:** tests/test_ingest.py::test_retry_failed
- **Command:** `uv run --frozen pytest tests/test_ingest.py::test_retry_failed`
- **Pass:** exit code 0

### Requirement: Isolate failures
The system SHALL record a failed page or file with its reason and continue with the remaining work.

#### Scenario: One bad page
- **WHEN** one page fails in its batch and again alone
- **THEN** the other pages are stored, the document is `partial`, and the failed page and reason are recorded

**Test Requirement**
- **ID:** T-DOCUMENT-INGESTION-011
- **File:** tests/test_ingest.py::test_bad_page_is_partial
- **Command:** `uv run --frozen pytest tests/test_ingest.py::test_bad_page_is_partial`
- **Pass:** exit code 0

#### Scenario: Corrupt file
- **WHEN** one file cannot be opened and another is valid
- **THEN** the first is `failed` with a reason, the second is `complete`, and the command exits non-zero after finishing

**Test Requirement**
- **ID:** T-DOCUMENT-INGESTION-012
- **File:** tests/test_ingest.py::test_corrupt_file_continues
- **Command:** `uv run --frozen pytest tests/test_ingest.py::test_corrupt_file_continues`
- **Pass:** exit code 0

#### Scenario: Unreadable EPUB folder
- **WHEN** an EPUB folder, or a folder inside it, cannot be read and another file is valid
- **THEN** the book is recorded as unreadable with a reason and the other file is imported

**Test Requirement**
- **ID:** T-DOCUMENT-INGESTION-025
- **File:** tests/test_ingest.py::test_unreadable_epub_folder_continues
- **Command:** `uv run --frozen pytest tests/test_ingest.py::test_unreadable_epub_folder_continues`
- **Pass:** exit code 0

#### Scenario: Worker killed
- **WHEN** the conversion worker dies during a batch
- **THEN** the import starts a new worker and continues

**Test Requirement**
- **ID:** T-DOCUMENT-INGESTION-013
- **File:** tests/test_ingest.py::test_worker_death
- **Command:** `uv run --frozen pytest tests/test_ingest.py::test_worker_death`
- **Pass:** exit code 0

### Requirement: Replace changed files safely
The system SHALL keep the old version of a changed file available until the new version is `complete` or `partial`, and SHALL keep serving the old version when the new one is `failed`.

#### Scenario: Changed file
- **WHEN** a file changes and its new import is interrupted, then completed
- **THEN** the old version is available after the interruption, and only the new version after completion

**Test Requirement**
- **ID:** T-DOCUMENT-INGESTION-014
- **File:** tests/test_ingest.py::test_changed_file_replacement
- **Command:** `uv run --frozen pytest tests/test_ingest.py::test_changed_file_replacement`
- **Pass:** exit code 0

#### Scenario: New version fails
- **WHEN** a file changes and its new version ends as `failed`
- **THEN** the old version is still served and `status` shows the failure

**Test Requirement**
- **ID:** T-DOCUMENT-INGESTION-023
- **File:** tests/test_ingest.py::test_failed_replacement_keeps_old
- **Command:** `uv run --frozen pytest tests/test_ingest.py::test_failed_replacement_keeps_old`
- **Pass:** exit code 0

### Requirement: Prune only on request
The system SHALL remove documents whose files are gone only through the `prune` command, which SHALL list them and require `--yes` to delete.

#### Scenario: File removed from source
- **WHEN** a source file is deleted, then `ingest`, `prune` and `prune --yes` run in turn
- **THEN** the document remains after the first two and is gone after the third

**Test Requirement**
- **ID:** T-DOCUMENT-INGESTION-015
- **File:** tests/test_ingest.py::test_prune_requires_yes
- **Command:** `uv run --frozen pytest tests/test_ingest.py::test_prune_requires_yes`
- **Pass:** exit code 0

#### Scenario: Source not mounted
- **WHEN** `prune --yes` runs while the source is missing or has no supported files
- **THEN** nothing is deleted and the command exits non-zero

**Test Requirement**
- **ID:** T-DOCUMENT-INGESTION-016
- **File:** tests/test_ingest.py::test_prune_refuses_missing_source
- **Command:** `uv run --frozen pytest tests/test_ingest.py::test_prune_refuses_missing_source`
- **Pass:** exit code 0

### Requirement: Report status
The system SHALL provide a `status` command that shows document counts by state and every failed file or page with its reason.

#### Scenario: Mixed results
- **WHEN** the database holds complete, partial and failed documents
- **THEN** the output shows the three counts and each failure reason

**Test Requirement**
- **ID:** T-DOCUMENT-INGESTION-017
- **File:** tests/test_ingest.py::test_status_report
- **Command:** `uv run --frozen pytest tests/test_ingest.py::test_status_report`
- **Pass:** exit code 0
