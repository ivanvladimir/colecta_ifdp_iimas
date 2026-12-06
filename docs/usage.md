# Using Colecta

Colecta collects read-speech recordings for voice corpora. The interface is in Spanish; the texts being read can be in any language.

## Roles

| Role | Who | What they do |
|------|-----|--------------|
| `user` (recorder) | Students and staff | Read assigned texts aloud and record them, on a laptop or phone. |
| `project_manager` | Project leads | Create projects, upload texts, assign recorders and reviewers. |
| `reviewer` | Reviewers | Listen to recordings and approve or reject each one, with an optional comment. |
| `admin` | Operators | Manage users at `/admin`. |

There is no open sign-up: an admin creates every account (see [CLI](configuration.md#cli)).

## Workflow

1. **A manager creates a project** at `/projects`, with a name, description, the BCP 47 code of the texts' language (e.g. `nah`) and a contact for recorders.
2. **The manager adds texts**: a TXT file, a CSV, or pasted lines (see [Text formats](#text-formats)).
3. **The manager adds members**: recorders and reviewers. What a member does in the project follows from their global role.
4. **Each recorder gives consent** (confirms being 18+ and agrees to take part) before they can record in that project.
5. **Recorders work through the texts one at a time.** They can also type a transcription when what they said differs from the prompt.
6. **Reviewers approve or reject** each recording. A recorder re-records any rejected text, which replaces the old recording.

Each (text, recorder) pair has exactly one recording, with status `pending`, `approved` or `rejected`.

## Text formats

| Source | Format | Keys |
|--------|--------|------|
| TXT | One text per non-empty line | `<file name>_<n>`; re-uploading the same file gives the same keys, and duplicates are skipped |
| Pasted | One text per non-empty line | `<date>_<n>`, counting on from earlier pastes that day |
| CSV | Two columns, `id,text`; the header row is optional | The `id` column |

Keys are stable identifiers for exports.

## Audio

Uploads accept WebM, Ogg, MP4/M4A, MP3 and WAV, up to 25 MB each. Files are stored under `data/recordings/`.
