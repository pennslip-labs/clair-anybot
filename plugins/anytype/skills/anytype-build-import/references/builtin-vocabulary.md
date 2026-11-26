# Built-in Anytype vocabulary

Generated from the AnyBlock vocabulary tables. Use these names exactly. A built-in name always means the built-in: never redeclare one in `properties.json` or as a custom type.

## Built-in types you can use directly

| Type | Layout | Built-in properties |
|---|---|---|
| Recipe | basic | Tag, Ingredients, Time |
| Note | note | Tag |
| Contact | profile | Tag, Company, Email, Phone |
| Bookmark | bookmark | Tag, Picture, Source |
| Task | todo | Tag, Assignee, Done, Due date, Linked Projects, Status |
| Book | basic | Tag, Author, Starred, Status, URL |
| Video | file | Added date, Origin, File extension, Size, Height, Width, Mime type, Camera, ISO, Camera aperture, Camera exposure |
| Movie | basic | Tag, Genre, Status |
| Query | set | Tag, Set of |
| Collection | collection | Tag |
| Diary Entry | basic | Tag, Mood |
| Page | basic | Tag |
| Image | image | Added date, Origin, File extension, Size, Height, Width, Mime type, Camera, ISO, Camera aperture, Camera exposure, Focal ratio |
| Audio | file | Added date, Origin, File extension, Size, Mime type, Artist, Album, Audio genre, Released year, Track #, Lyrics |
| Goal | todo | Tag, Due date, Progress, Status |
| File | file | Added date, Origin, File extension, Size, Mime type |
| Project | basic | Tag |
| Chat | chatDerived | Tag |

## Built-in properties you can set (format in authoring terms)

| Property | Format |
|---|---|
| Album | text |
| Artist | text |
| Assignee | objects |
| Audio genre | text |
| Author | objects |
| Camera | text |
| Camera aperture | text |
| Camera exposure | text |
| Collection of | objects |
| Company | objects |
| Description | text |
| Done | checkbox |
| Due date | date |
| Email | email |
| Focal ratio | number |
| Genre | multi_select |
| Height | number |
| ISO | number |
| Ingredients | text |
| Linked Projects | objects |
| Lyrics | text |
| Mood | multi_select |
| Phone | phone |
| Priority | number |
| Progress | number |
| Released year | number |
| Size | number |
| Source | url |
| Starred | checkbox |
| Status | select |
| Tag | multi_select |
| Tasks | objects |
| Time | number |
| Track # | number |
| URL | url |
| Width | number |

Always available on every object: `Name`, `Description`, and `Favorited` (boolean).

## System-managed (never set these)

Added date, Backlinks, Created by, Created in context, Creation date, File extension, Import Type, Last message date, Last modified by, Last modified date, Last opened date, Links, Notification subscribers, Object type, Origin, Source object, Space join date
