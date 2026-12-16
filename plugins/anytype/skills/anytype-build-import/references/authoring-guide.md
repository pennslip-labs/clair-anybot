# Authoring an AnyBlock v2 bundle

Adapted from the AnyBlock project's own authoring skill (MIT licensed, Any Association; see `LICENSE-any-block.md`). All paths are relative to this `references/` folder.

## Files you may read

| Need | File |
|---|---|
| Object, type and template grammar | `schema/object.schema.json` |
| `index.json` grammar | `schema/index.schema.json` |
| `properties.json` grammar | `schema/properties.schema.json` |
| Built-in type and property names | `builtin-vocabulary.md` |
| Rich inline text (bold, links, mentions) | `inline-markup.md` |
| A complete working bundle | `example-habit-tracker/` (index, properties, one type, three objects) |

Read the example first, then the schemas only for the fields you need. Write `"formatVersion": "2.0"` and `$schema` set to `https://schemas.anytype.io/anyblock/2.0/authoring/<object|index|properties>.schema.json` in every file.

## Bundle layout

```text
bundle/
  index.json          # name, entrypoint (required), optional widgets
  properties.json     # only when you declare new shared properties
  types/<type>.json   # one per new custom type
  objects/<name>.json # one per object
```

## Modeling rules

- **Types.** Reuse a built-in type when it fits (Task, Project, Contact, Book, Recipe, Note, Goal, Diary Entry...). Define a custom type only for a genuinely new kind of record. Avoid `"type": "Page"` when a better type exists. Never give a custom type the name of a built-in one.
- **Custom type document** (`types/x.json`): `kind: "object_type"`, `internal_key` (lowercase, unique), `id: "type-<internal_key>"`, `properties.Name` (display name), and `type_settings` with `layout` (`basic`, `profile`, `todo`, `note`), `plural_name`, `default_view` and `property_definitions`. Put a `dataview` block in its `blocks` so the type opens with useful views.
- **Properties.** Reuse built-in properties by exact name (`Due date`, `Status`, `Assignee`, `Tag`, `URL`...). Declare new ones once in `properties.json` with `name`, `format`, optional `description`, `options` (select / multi_select) and `object_types` (objects). Reference them by display name from `type_settings.property_definitions`. Use `"section": "featured"` for the few values to show first. Never redeclare a built-in property.
- **Formats and values.** `text` string; `number` JSON number; `checkbox` boolean; `date` RFC 3339 UTC string (`2026-03-01T09:00:00Z`); `url`, `email`, `phone` strings; `select` and `multi_select` an array of option names, even for one choice; `objects` and `files` an array of bundle-local object ids. Relationships between records are `objects` properties, not text.
- **Objects.** Every object has a unique bundle-local `id`, a `type` (display name), `properties.Name`, the type's applicable properties filled from the user's material, and a non-empty `blocks` array with real content. Omit unknown values rather than inventing them. Mark any invented sample data as sample data.
- **Blocks.** A flat array in reading order. Omit `indent` at level 0 and raise it by at most one per child. No `children` arrays, no block ids, no title block (the title is `properties.Name`). Supported types include `paragraph`, `heading_1`-`heading_3`, `bulleted_list_item`, `numbered_list_item`, `checkbox`, `toggle`, `quote`, `callout`, `code`, `divider`, `link` (with `object_id`), `bookmark`, `table`, `dataview`.
- **Views.** A type's `dataview` block lists `properties` and `views` (`table`, `list`, `gallery`, `kanban` with `group_by`, `calendar`) with `columns`, `sorts` and `filters`. Filter conditions: `equal`, `not_equal`, `greater`, `less`, `contains`, `in`, `not_in`, `all_in`, `empty`, `not_empty`; date filters may use `date_preset`. Omit view and filter ids. Do not claim computed metrics the bundle does not implement.
- **Index.** `entrypoint` is required: the id of an object or a type document in the bundle. Omit `widgets` unless the user asked for sidebar entries.

## Import behaviour to remember

- The bundle only **creates** objects, types and properties. On import, Anytype assigns the real ids and creates the types, properties and select options itself. With direct apply, `scripts/apply_bundle.py` does the same through the API in dependency order and cannot set type views, templates, widgets or query sources.
- Importing into an existing space ignores the bundle's `name`, `icon` and homepage; declared `widgets` are merged into the sidebar. A widget whose target does not resolve disappears silently, so the validator treats it as an error.
- References use bundle-local ids, never file names or titles.

## Known limits (tell the user when they apply)

- **Cannot edit existing objects.** Importing a changed copy creates a new object next to the old one.
- **Importing twice duplicates.** Re-importing the same bundle creates the objects again.
- **Types and properties that already exist in the space.** Built-in names are safe. A custom type or property that already exists in the space is unknown to the validator and may be created again as a second copy if the bundle redeclares it. Prefer built-ins or new names, and ask the user before redeclaring an existing one.
- Whether a given Anytype build reads the v2 bundle zip directly or only the native (v1) snapshot format is something the user confirms on the first import; see the SKILL fallback.
