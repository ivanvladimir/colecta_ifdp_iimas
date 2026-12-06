# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- **Recorders** (`user` role): university students and staff who read assigned texts aloud. They record on a mix of laptops and phones, so recording has to work equally well on both.
- **Project managers** (`project_manager`): create recording projects, upload the texts (TXT, CSV or pasted), and assign recorders and reviewers.
- **Reviewers** (`reviewer`): listen to recordings and approve or reject each one, with an optional comment.
- **Admins** (`admin`): manage users through `/admin`.

## Product Purpose

Colecta collects read-speech recordings to build voice corpora for low-resource languages, such as Indigenous and other under-represented languages and varieties of Mexico. Success means a project ends up with a complete, reviewed set of recordings: one approved recording per text per recorder, ready to export with stable text keys.

## Positioning

Colecta is a closed, project-based tool. Unlike open crowdsourcing platforms, managers choose who records and who reviews, each project has its own texts, and every recording goes through human review. It is built for corpora in languages that general-purpose platforms do not serve well.

## Operating Context

- Interface language: Spanish (`lang="es"`). The texts being recorded may be in other languages.
- Flow: a manager sets up a project and its texts → recorders work through the texts one at a time → reviewers approve or reject each recording → a recorder re-records any rejected text, which replaces the old recording.
- Server-rendered app: FastAPI + Jinja + HTMX/Alpine, styled with Tailwind/DaisyUI.

## Capabilities and Constraints

- Each (text, recorder) pair has exactly one recording, with status `pending`, `approved` or `rejected`.
- Text keys come from the CSV, or are generated as `<file name>_<n>` / `<date>_<n>`. They are stable identifiers for exports.
- Accounts are created by admins; there is no open sign-up.
- Undecided: export format and workflow, and per-project instructions or consent text for recorders.

## Brand Commitments

- The look should be more vibrant than the current one (DaisyUI `emerald` theme). This was requested by the project owner on 2026-12-06.

## Evidence on Hand

None yet: no real projects, corpora, partner institutions or testimonials have been supplied. Do not invent any.

## Product Principles

1. **The recording task comes first.** A recorder should always know which text to read, whether the take was captured, and what comes next.
2. **Plain language everywhere.** Instructions and status messages must be understandable by readers with low literacy and by people new to technology.
3. **Work on weak connections.** Never lose a recording to a slow or dropped upload; show the upload state clearly.
4. **Respect the language.** Show texts exactly as written, including uncommon characters and diacritics, at a comfortable reading size.
5. **Review should be fast and fair.** Reviewers need to listen, decide and leave a comment with minimal friction, and recorders need to see clearly why a recording was rejected.

## Accessibility & Inclusion

- Target: WCAG 2.2 AA.
- Some recorders may have low literacy: keep copy short and concrete, and back actions with clear state rather than text alone.
- Some recorders may be older or uncomfortable with technology: use large tap targets and forgiving flows, with no time pressure.
- Some recorders may be on slow or unreliable mobile data: keep pages light and make upload retries and progress visible.
