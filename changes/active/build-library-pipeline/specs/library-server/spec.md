# Spec Delta: library-server

## Purpose

Lets authenticated AI clients on the LAN search and read the library without being able to change it.

## ADDED Requirements

### Requirement: Search passages
The system SHALL return ranked passages for a keyword query with document ID, title, position, heading and snippet, and SHALL support all-words, any-word and exact-phrase matching.

#### Scenario: Known phrase
- **WHEN** a client searches for a phrase that appears on one page
- **THEN** the first result names that document and page

**Test Requirement**
- **ID:** T-LIBRARY-SERVER-001
- **File:** tests/test_server.py::test_search_known_phrase
- **Command:** `uv run --frozen pytest tests/test_server.py::test_search_known_phrase`
- **Pass:** exit code 0

#### Scenario: Query punctuation
- **WHEN** a query contains quotes, `*`, `-`, `:` or FTS5 operators such as `NEAR`
- **THEN** the text is treated as plain words and no syntax error is returned

**Test Requirement**
- **ID:** T-LIBRARY-SERVER-002
- **File:** tests/test_server.py::test_search_special_characters
- **Command:** `uv run --frozen pytest tests/test_server.py::test_search_special_characters`
- **Pass:** exit code 0

#### Scenario: No match and empty query
- **WHEN** a client sends a query with no matches, then an empty query
- **THEN** the first returns an empty result and the second returns an error explaining that words are required

**Test Requirement**
- **ID:** T-LIBRARY-SERVER-003
- **File:** tests/test_server.py::test_search_empty_cases
- **Command:** `uv run --frozen pytest tests/test_server.py::test_search_empty_cases`
- **Pass:** exit code 0

#### Scenario: Match modes
- **WHEN** the words `red` and `fox` appear together in one passage as "red fox", in another as "fox was red", and in a third only as `red`
- **THEN** `phrase` returns the first, `all` returns the first two, and `any` returns all three

**Test Requirement**
- **ID:** T-LIBRARY-SERVER-013
- **File:** tests/test_server.py::test_match_modes
- **Command:** `uv run --frozen pytest tests/test_server.py::test_match_modes`
- **Pass:** exit code 0

#### Scenario: Invalid input
- **WHEN** a tool receives a negative limit, a limit over the maximum, a start after its end, or `%` as a title filter
- **THEN** out-of-range values return a clear error, and `%` matches only titles that contain that character

**Test Requirement**
- **ID:** T-LIBRARY-SERVER-014
- **File:** tests/test_server.py::test_input_validation
- **Command:** `uv run --frozen pytest tests/test_server.py::test_input_validation`
- **Pass:** exit code 0

### Requirement: Browse and read documents
The system SHALL list documents, describe one document, and return page or section text by position, with at most 10 units and 60,000 characters per read. A unit longer than that SHALL be readable in parts.

#### Scenario: Read past the limit
- **WHEN** a client asks for 25 pages
- **THEN** at most 10 are returned with the position to continue from

**Test Requirement**
- **ID:** T-LIBRARY-SERVER-004
- **File:** tests/test_server.py::test_read_is_bounded
- **Command:** `uv run --frozen pytest tests/test_server.py::test_read_is_bounded`
- **Pass:** exit code 0

#### Scenario: Unknown document or position
- **WHEN** a client asks for a document or position that does not exist
- **THEN** a clear error is returned, including the valid range for a known document

**Test Requirement**
- **ID:** T-LIBRARY-SERVER-005
- **File:** tests/test_server.py::test_read_unknown
- **Command:** `uv run --frozen pytest tests/test_server.py::test_read_unknown`
- **Pass:** exit code 0

#### Scenario: Unfinished documents
- **WHEN** a document is `in_progress` or `failed`
- **THEN** it does not appear in listings, search results or reads

**Test Requirement**
- **ID:** T-LIBRARY-SERVER-006
- **File:** tests/test_server.py::test_unfinished_hidden
- **Command:** `uv run --frozen pytest tests/test_server.py::test_unfinished_hidden`
- **Pass:** exit code 0

#### Scenario: Very long unit
- **WHEN** a client reads a 150,000-character unit and follows each continuation
- **THEN** the parts join to the full text and the reading ends

**Test Requirement**
- **ID:** T-LIBRARY-SERVER-015
- **File:** tests/test_server.py::test_read_long_unit
- **Command:** `uv run --frozen pytest tests/test_server.py::test_read_long_unit`
- **Pass:** exit code 0

### Requirement: Stay read-only
The system SHALL expose no tool that accepts SQL or file paths, and SHALL open the database read-only.

#### Scenario: Write attempt
- **WHEN** a write is attempted through the server database connection
- **THEN** SQLite refuses it, and the tool list holds exactly the four documented tools

**Test Requirement**
- **ID:** T-LIBRARY-SERVER-007
- **File:** tests/test_server.py::test_read_only
- **Command:** `uv run --frozen pytest tests/test_server.py::test_read_only`
- **Pass:** exit code 0

### Requirement: Require a token
The system SHALL reject MCP requests without the configured bearer token and SHALL refuse to start with a missing token or one shorter than 32 characters.

#### Scenario: Missing or wrong token
- **WHEN** an HTTP client sends no token, then a wrong token, then the right token
- **THEN** the first two receive 401 and the third can list tools

**Test Requirement**
- **ID:** T-LIBRARY-SERVER-008
- **File:** tests/test_server.py::test_token_required
- **Command:** `uv run --frozen pytest tests/test_server.py::test_token_required`
- **Pass:** exit code 0

#### Scenario: Weak configuration
- **WHEN** the server starts with no token or a short token
- **THEN** it exits non-zero without printing the token value

**Test Requirement**
- **ID:** T-LIBRARY-SERVER-009
- **File:** tests/test_server.py::test_refuses_weak_token
- **Command:** `uv run --frozen pytest tests/test_server.py::test_refuses_weak_token`
- **Pass:** exit code 0

### Requirement: Check the Host header
The system SHALL reject requests whose Host header is not a loopback name or a configured allowed host.

#### Scenario: Unexpected host
- **WHEN** a request with a valid token names an unlisted host
- **THEN** the request is rejected

**Test Requirement**
- **ID:** T-LIBRARY-SERVER-010
- **File:** tests/test_server.py::test_host_check
- **Command:** `uv run --frozen pytest tests/test_server.py::test_host_check`
- **Pass:** exit code 0

### Requirement: Report health
The system SHALL provide `/health` without a token and SHALL reveal only whether the database can be read.

#### Scenario: Database missing, then present
- **WHEN** `/health` is requested before and after the database exists
- **THEN** it returns 503 `unavailable`, then 200 `ok`, without a restart

**Test Requirement**
- **ID:** T-LIBRARY-SERVER-011
- **File:** tests/test_server.py::test_health
- **Command:** `uv run --frozen pytest tests/test_server.py::test_health`
- **Pass:** exit code 0

### Requirement: Run in a locked-down container
The system SHALL provide a container that runs as a non-root user with a read-only root filesystem and a read-only data mount, without PyTorch or Docling.

#### Scenario: Container start
- **WHEN** the compose service starts with a sample database
- **THEN** `/health` returns 200, an authenticated search works, the process is not root, writing to `/data` and to the root filesystem fails, and neither `torch` nor `docling` can be imported

**Test Requirement**
- **ID:** T-LIBRARY-SERVER-012
- **File:** tests/test_container.py::test_compose_service
- **Command:** `uv run --frozen pytest tests/test_container.py::test_compose_service -m container`
- **Pass:** exit code 0
