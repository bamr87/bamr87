# The space map

> What every fleet repository commits, by size, type and folder, and what is worth making smaller or reorganizing.

[Constitution § 41](constitution.md) limits what a repository may hold. The space map is where a person sees it: a map of the fleet, a map of one repository down to a single file, and a list of findings that each say why and what to do. It proposes; it never deletes, moves or files anything.

|  |  |
| --- | --- |
| **Page** | Fleet → **Space map** (`/space`, and `/space/<repo>` for one repository), on a console only |
| **CLI** | `tools/dash space [repo] [--path FOLDER] [--rule RULE] [--limit N] [--json]` |
| **MCP** | `fleet_space` (`repo`, `path`, `rule`, `limit`); no console needed |
| **API** | `GET /api/space` (`fleet-space/v1`) · `GET /api/space/{repo}` (`repo-space/v1`) · `view=brief` for either without the file list |
| **Module** | [`tools/fleetcore/space.py`](../tools/fleetcore/space.py) |
| **Settings** | `_data/fleet.yml` `space:` ([FLEET-CONFIG.md](FLEET-CONFIG.md#space)) |

## What it reads

Git objects at each checkout's `HEAD`: the tree for paths and sizes, a text search for line counts and for the file names the text mentions, the log for each file's last change and number of commits, and the object store for the size of the history. Everything comes from one commit, so two people on the same commit see the same numbers, and the answer is kept until the checkout moves. The whole fleet takes about 1.5 seconds the first time. It reads no network and writes nothing.

What it does not count: files git does not track or ignores (`node_modules/`, build output, virtual environments), Git LFS content (the pointer is counted), and a submodule's files inside its parent (each is its own repository on the map). A repository that is not checked out on this machine is listed with that reason. In a shallow clone the last change is unknown and says so.

## The page

**The fleet** (`/space`) opens with four numbers: what is committed, how much of it is worth a review, the git history, and what several repositories each keep. The map draws a box for every repository, split by file type and sized by bytes, files or lines. **Where to start** ranks the largest groups of files to review, **Every repository** is the sortable table behind the map, and the last section lists files that are byte for byte the same in several repositories.

**One repository** (`/space/<repo>`) has three tabs:

- **Map** draws its folders and files. Size the boxes by bytes, files or lines; colour them by type, by last change or by what is worth a review. Clicking a folder opens it and clicking a file shows what it is and links to it on GitHub. The list beside the map holds the same folders and files, so everything the drawing does works from the keyboard and with a screen reader. The address keeps the folder, the file, the measure and the colour: Back goes up, and a view can be sent to someone.
- **Review** lists the findings with their files, where they are concentrated, why they matter and what to do. **Copy as an issue** puts one finding on the clipboard as Markdown with a checklist.
- **Files** is the plain table with a filter by path and type.

A project's page links to its map.

## The findings

| Finding | Id | Starts at |
| --- | --- | --- |
| Files over the size limit | `large-file` | `space.defaults.committed_file` (§ 41) |
| Images over the image limit | `heavy-image` | `space.defaults.image` (§ 41) |
| The same content committed more than once | `copy` | `review.copy_min_kb` |
| Looks built or vendored | `built` | a build or dependency folder, a minified file, or source with more than 200 bytes to a line |
| Not mentioned anywhere in the repository | `unnamed-file` | `space.defaults.unused_files` (§ 41) and `review.unnamed_min_kb` |
| Git history far larger than the files | `history` | `review.history_ratio` and `review.history_min_mb` |
| Folders with many code files side by side | `crowded-folder` | `review.folder_files` |
| Long source files | `long-file` | `review.file_lines` |
| Files deep in the tree | `deep-path` | `review.folder_depth` |

The first six are about space, the last three about organization. A finding is a question. `unnamed-file` is the least certain: a file loaded by its folder, such as a theme's wallpapers, is never named, so look for the code that reads the folder before removing one, or list it under `unused_files.keep`. A picture a visual test compares with (`*-snapshots/`) is left out, because its runner finds it by the folder.

**To review** counts a file once, under the first finding of the table that names it, so the rows of **Where to start** add up to it. For a set of copies it counts the extra ones. The history is not in it: rewriting history needs the maintainer's approval for that repository (§ 41.7).

Files named in a repository's `.github/lint-exclude` are left out of the § 41 limits, and an archived repository gets no findings at all (§ 41.9). Its map still shows what it holds.

## Private by default

The map names the files of private repositories, so it sits behind the console's token and is not part of the public snapshot. The published page says it runs on a console. No fleet snapshot of it is committed.

## Why ECharts

The map is [Apache ECharts](https://echarts.apache.org/)' treemap (Apache-2.0). It lays out several thousand nested boxes on one canvas, hides what is too small to see and shortens labels to fit. Recharts, which the console already uses, draws each box as an SVG element and has no nested headers. Only the treemap, its tooltip and the canvas renderer are loaded, in a chunk of about 150 kB (gzip) that loads with the drawing.

There is no terminal tab: `tools/dash space` prints the same numbers and findings in a terminal.

## Adding a finding

Add it to `RULES` in [`tools/fleetcore/space.py`](../tools/fleetcore/space.py) at the place its certainty gives it, fill it in `findings()`, put its size in `space.review`, mirror its id in `SPACE_RULES` ([`tools/console/mcp_layer/aci.py`](../tools/console/mcp_layer/aci.py)), and add a case to [`tools/test_fleetcore_space.py`](../tools/test_fleetcore_space.py) for what it must find and what it must leave out. The page draws it from the document with no change.
