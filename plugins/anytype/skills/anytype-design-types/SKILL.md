---
name: anytype-design-types
description: This skill should be used when the user asks to "create an Anytype type", "add a new object type", "add a property/relation to a type", "create a relation", "modify a type", "add tags to a select property", "design a schema in Anytype", "set up templates", or wants to restructure how information is modeled in Anytype.
version: '0.3.0'
---

# Design Types and Relations

Types, properties (relations), select options and sample objects are declared in an AnyBlock bundle and created in the write space by `apply_bundle.py`, in the order the API needs: properties, then types, then everything that uses them. Load the `anytype-build-import` skill and follow its workflow; this skill adds what is specific to schema design.

## Vocabulary

- **Type**: a kind of object (Book, Project, Meeting). A custom type is a document in `types/`.
- **Property** (relation): a field such as Status or Due date. New shared properties live in `properties.json`.
- **Option / tag**: allowed values of a `select` or `multi_select` property, declared on the property.
- **Template**: a document with `kind: "template"` and `template_for` naming its type.

## Workflow

1. **Understand the goal.** Ask at most two or three questions about what the user tracks and how they use it (views, filters, linking).
2. **Audit what exists.** Read the write space's types and properties. Reuse a built-in or existing property when its meaning and format fit. Flag near-duplicates.
3. **Propose the design.** Present a table before writing anything:

   | Type | Property | Format | Notes (options, links, reuse or new) |
   |---|---|---|---|

   Include featured properties, select options, and any sample objects.
4. **Wait for explicit approval.** Then generate the bundle: one `types/*.json` per new type, shared properties in `properties.json`. Set `entrypoint` to the main type's id (`type-<internal_key>`), so no extra page is needed. Add a `dataview` block of views only if the import zip route will be used, since direct apply does not set views.
5. **Dry-run, apply and report** as `anytype-build-import` describes. Read the gate lines: types must verify before anything that depends on them is created.

## Rules

- **Direct apply creates only.** It reuses an existing type or property and never changes it. It will not rename a type, change a property's format (that is reported as a conflict), or remove anything. For an existing type that needs another property, you may try the Anytype update-type tool in the write space after the user confirms, then read the type back; if it did not take, say so and offer a new type with a new name, or the manual steps in Anytype's type editor.
- **Views, templates and widgets** are not applied by direct apply (no documented API route to write them was found; see the probe ledger). If the user wants them, deliver the same bundle as an import zip (or as a second step after direct apply).
- Never redeclare a built-in type or property. A declared property that already exists with the same name and format is reused; with a different format it is a conflict to resolve with the user.
- Property formats cannot change later, so choose them carefully: relationships are `objects` properties constrained with `object_types`, categories are `select` with consistent options, history needs dated records.
- Use clear singular type names and match the naming conventions already in the space.
- Add sample objects only if the user wants them, and label them as samples.
