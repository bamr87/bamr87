# docs/consolidation.d/ — one record per repository move

> What the hub did each time a repository was added, absorbed or retired, one file per move, so two such pull requests never edit the same line.

The story, the import recipe and the open decisions are in [CONSOLIDATION.md](../CONSOLIDATION.md). These records are permanent: nothing compiles or deletes them, and there is no list to update when one is added. The file names, sorted, are the timeline.

## Adding one

The pull request that adds or retires the repository writes `YYYY-MM-DD-<slug>.md` here, and does not edit `CONSOLIDATION.md`:

```markdown
# <repository> retired, absorbed by <target>

**Source:** owner/name. **Target:** owner/name, at `path/`, or none. **Pull request:** link. **History:** merge commit, squash, or a bundle and where it is kept.

What moved, what was left behind and why, what left the hub's registry, and what is still to do.
```
