---
name: anytype-summarize
description: This skill should be used when the user asks to "summarize my Anytype space", "what's in my Anytype", "brief me on a topic from my notes", "what changed recently in Anytype", "summarize this Anytype object", "summarize the chat/channel", or wants an overview of content stored in Anytype.
version: '0.1.0'
---

# Summarize Anytype Content

Produce accurate, scannable summaries of what is stored in the user's Anytype knowledge base. This skill is read-only: never create or modify anything.

## Workflow

1. **Pin down scope.** Determine which of these the user wants, asking one short question only if it is truly unclear:
   - A whole space (overview of what it contains)
   - A topic (search across one or all spaces)
   - A single object or a list/collection
   - Recent activity (objects created or modified lately)
   - A chat channel, if the Anytype tools expose chats. If they do not, say so plainly and offer to summarize related objects instead.
2. **Find the space.** List spaces and match by name. If several could match, ask which one.
3. **Gather content.** Use search (global or per-space) and fetch the relevant objects. For large spaces, sample by type first (list types, count or list objects per type), then read the most relevant or most recently modified objects in full.
4. **Summarize.** Write for someone who has not seen the material.

## Output shape

- Start with a 2-3 sentence overview.
- Follow with grouped findings (by type, theme, or time), using short bullets.
- Name the source objects for each point so the user can find them.
- For space overviews, include: the main types in use and rough counts, the most active areas, and anything that looks stale or unfinished.
- For recent-activity summaries, order by date, newest first.

## Rules

- Report only what is in the objects. Mark inferences as inferences.
- If a search returns nothing, say so and suggest alternate search terms rather than guessing.
- If results were truncated or sampled, state how many objects were read versus found.
- End by offering one natural follow-up (for example, updating a record or tidying a type) without performing it.
