# Video project structure (durable rule)

Applies to every new video or reel project. Based on common studio practice: a shallow template, identical across projects, with bins that mirror the disk and source media that never moves after linking.

## Project layout
```
<Project>/
  Reel/                       # per the Iktifa rule: one numbered folder per reel
    01_<slug>/
    02_<slug>/
  _source/                    # original camera/screen footage, read-only
  _audio/                     # VO, music, SFX (original files)
  _graphics/                  # logos, fonts, template copies used by this project
  _proxies/                   # generated proxies and caches; safe to delete
  _exports/                   # rendered outputs only
  00_README.md                # what this project is, reel order, status
```

Inside each `Reel/NN_<slug>/`, use the same shape:
```
NN_<slug>/
  project/     # .aep, .prproj or HyperFrames composition files
  media/       # reel-specific cuts and assets that link to _source/ and _audio/
  renders/     # draft and final renders
  notes.md     # script, timing, decisions
```

## Rules
1. **Shallow and identical.** Do not invent new top-level folders for one project; add a note in `00_README.md` instead.
2. **Source is read-only.** Never move, rename, or re-encode files in `_source/` after a project links to them. Make proxies or cut copies elsewhere.
3. **Numbered reels.** Number reels in playback order (`01`, `02`, ...). Never reuse a number; a deleted reel keeps its number.
4. **Mirror the disk.** The editor's bins match folder names on disk, so relinking after a move stays simple.
5. **Names:** `YYYY-MM-DD_<project>_<reel>_<shot>_<take>` for source files, lowercase with underscores. Comps and layers get a function name plus a version suffix (for example `title_v02`), never default names like `Comp 1`.
6. **Precomp per job.** One precomp per independent piece (title, lower third, caption track), so the main comp stays readable.
7. **Save the starter.** Keep an empty copy of this layout as the starter template for new projects.
8. **Handoff.** Before archiving or sending, collect used media (After Effects: Collect Files; Premiere: Project Manager; Resolve: Media Management) and remove unused assets. Keep `00_README.md` current.
9. **Asset memory.** Templates and reference footage are listed in the template catalog (`video-production-pipeline/templates/templates.json`) and the Iktifa project memory. Add new templates there, not in chat.

## Sources
- [Mastering Video File Organization And Folder Structure](https://massive.io/file-transfer/mastering-video-file-organization/)
- [Pro Video Editing Folder Structure Studios Actually Use](https://www.cutpointstudio.com/blog/the-professional-video-editing-folder-structure)
- [How to Organize Video Files for Editing (8-Step System)](https://www.recharm.com/blog/organize-video-files)
- [How to Organize an After Effects Project (2026)](https://filmit.io/blog/how-to-organize-an-after-effects-project/)
- [How to Organize After Effects Projects](https://juicy.tools/docs/organize-after-effects-projects/)

Folder names are conventions from these sources, not official Adobe guidance. Adjust after the first real project.
