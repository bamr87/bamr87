# UX audit — http://127.0.0.1:5173

48 page(s) at 1335×954 · 0 critical · 5 warning · 29 advisory · navigation 2 · organization 15 · ui 2 · dev 15 · 2026-12-02T04:27:50.177Z

| norm | status | verdict | findings |
| --- | --- | --- | --- |
| UPS-FE-10 | adopted | warn | 1 |
| UPS-FE-16 | adopted | pass | 0 |
| UPS-FE-17 | adopted | pass | 0 |
| UPS-FE-31 | adopted | warn | 1 |
| UPS-FE-52 | adopted | pass | 0 |
| UPS-FE-53 | adopted | warn | 2 |
| UX-NAV-01 | proposed | warn | 1 |
| UX-NAV-02 | proposed | warn | 2 |
| UX-NAV-03 | proposed | pass | 0 |
| UX-ORG-01 | proposed | warn | 10 |
| UX-ORG-02 | proposed | warn | 1 |
| UX-UI-01 | proposed | pass | 0 |
| UX-UI-02 | proposed | warn | 1 |
| UX-DEV-01 | proposed | warn | 15 |

| story | verdict |
| --- | --- |
| UX-STORY-01: the page to say it is the page I asked for | warn |
| UX-STORY-02: short sections with distinct names | warn |
| UX-STORY-03: the page's point within the first screens, not under a wall of rows | warn |
| UX-STORY-04: every control to say what it does, and no two choices to read the same | warn |
| UX-STORY-05: to be told and to recover, never a blank page or a spinner that never ends | warn |
| UX-STORY-06: nothing to scroll sideways and pages to settle quickly | warn |
| UX-STORY-07: each edit to land in place | warn |

| sev | category | page | finding |
| --- | --- | --- | --- |
| warn | navigation | `/desktop` | The page has no top heading |
| warn | navigation | `/desktop` | 0 main landmarks |
| warn | organization | `/features` | 10.4 screens tall |
| warn | ui | `/github` | 1 image(s) without alt text |
| warn | ui | `/harnesses/health` | 3 error(s) in the browser console |
| info | dev | `src: components/GlobalKeys.tsx` | An edit reloads the whole tab instead of hot-swapping it |
| info | dev | `src: github/useGhAction.tsx` | An edit reloads the whole tab instead of hot-swapping it |
| info | dev | `src: jobs/DispatchInputs.tsx` | An edit reloads the whole tab instead of hot-swapping it |
| info | dev | `src: jobs/JobLog.tsx` | An edit reloads the whole tab instead of hot-swapping it |
| info | dev | `src: jobs/JobRunner.tsx` | An edit reloads the whole tab instead of hot-swapping it |
| info | dev | `src: jobs/OpForm.tsx` | An edit reloads the whole tab instead of hot-swapping it |
| info | dev | `src: pages/Apps.tsx` | An edit reloads the whole tab instead of hot-swapping it |
| info | dev | `src: pages/ContentSites.tsx` | An edit reloads the whole tab instead of hot-swapping it |
| info | dev | `src: pages/Desktop.tsx` | An edit reloads the whole tab instead of hot-swapping it |
| info | dev | `src: pages/HealthPage.tsx` | An edit reloads the whole tab instead of hot-swapping it |
| info | dev | `src: pages/Nodes.tsx` | An edit reloads the whole tab instead of hot-swapping it |
| info | dev | `src: pages/RepoApp.tsx` | An edit reloads the whole tab instead of hot-swapping it |
| info | dev | `src: pages/WorkBoard.tsx` | An edit reloads the whole tab instead of hot-swapping it |
| info | dev | `src: pages/WorkFlow.tsx` | An edit reloads the whole tab instead of hot-swapping it |
| info | dev | `src: pages/Workflows.tsx` | An edit reloads the whole tab instead of hot-swapping it |
| info | organization | `/containers` | took 9.0 s to settle |
| info | organization | `/costs` | 974 controls on one page |
| info | organization | `/deep-dive` | 252 controls on one page |
| info | organization | `/features` | 242 controls on one page |
| info | organization | `/github` | Heading levels skip from h1 to h3 |
| info | organization | `/live` | took 15.6 s to settle |
| info | organization | `/observe/lines` | 9.8 screens tall |
| info | organization | `/observe/lines` | 230 controls on one page |
| info | organization | `/observe/traces` | 6.8 screens tall |
| info | organization | `/observe/traces` | 229 controls on one page |
| info | organization | `/switches` | 7.5 screens tall |
| info | organization | `/work` | 423 controls on one page |
| info | organization | `nav: Fleet` | 13 pages in one section |
| info | organization | `nav: Harnesses` | 10 pages in one section |
