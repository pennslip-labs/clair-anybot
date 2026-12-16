---
name: anytype-update-records
description: This skill should be used when the user asks to "create an Anytype object", "add a note/task/page in Anytype", "update this Anytype record", "change a property on an object", "tag these objects", "add to a collection", "archive/delete an Anytype object", or otherwise wants to create or edit objects in Anytype.
version: '0.3.0'
---

# Create and Edit Anytype Records

New records are created by building an AnyBlock bundle and applying it directly to the write space. Load the `anytype-build-import` skill and follow its workflow; this skill adds what is specific to records.

## Creating records

1. **Locate the write space and its schema.** Use read-only tools to see the types and properties the space already has.
2. **Choose the type** for each record: a built-in type or an existing type's name (Task, Project, Contact, Book, Note...). Fill properties from the user's material with the right formats: select values as arrays of option names, dates as UTC timestamps, relationships as `objects` ids pointing at other objects in the same bundle.
3. **Preview, then confirm.** List every object to be created: type, title, property values, one-line body summary. For batches show the full list and count.
4. **Build, dry-run, apply, report** exactly as `anytype-build-import` describes. Needed properties and select options are declared in the bundle and created in the right order.

## Editing, tagging, collections, archiving and deleting existing objects

`apply_bundle.py` only creates. For changes to objects that already exist, use the Anytype tools directly, one object at a time, and only in the write space:

- Show the exact change (object name, property, old value, new value) and get a yes before each write, or a single yes for a clearly listed batch.
- After each write, read the object back and confirm the change is there. If it is not, say so; do not retry blindly.
- **Archive or delete:** only on explicit confirmation naming the objects. State that deletion may be hard to undo.
- **Add to an existing collection:** use the list tools, then read the collection back to confirm membership. If the tool does not support it, say so and offer a new collection built through a bundle.
- If a tool refuses or behaves differently from expected, report the exact error. Nothing here is verified until it has been read back.

## Rules

- Never write outside the write space.
- Preserve the user's wording. Do not invent values to fill properties; omit unknown ones.
- Never reuse a bundle folder name for different content: the state file ties a folder to what was created. A rerun of the same bundle does not duplicate objects.
- If a needed property does not exist, declare it in the bundle's `properties.json`. If a whole new type is needed, use the `anytype-design-types` workflow.
