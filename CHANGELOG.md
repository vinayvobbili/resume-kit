# Changelog

## Unreleased

### Fixed

- `resume build` no longer overwrites a good PDF and .docx with a build that spills past its page target. Builds render in a temp folder and are moved into place only once they hit the target; a spilled build is written as `<name>.spill.pdf` / `.spill.docx` beside the real files, exits non-zero with the page count and lines over, and leaves the files and the `copy_to` copies untouched.

### Added

- `resume build --allow-spill` (MCP `build_version`: `allow_spill`) replaces the files with a spilled build anyway, with a warning.
- The build a good one replaces is kept as `<name>.prev.pdf` / `.prev.docx` (one generation); a spilled build never replaces it.
