# UX audit — http://127.0.0.1:5173

48 page(s) at 1335×954 · 4 critical · 19 warning · 16 advisory · navigation 8 · organization 17 · ui 14 · 2026-12-02T04:04:47.033Z

| sev | category | page | finding |
| --- | --- | --- | --- |
| crit | navigation | `/` | 7 request(s) the page needs failed |
| crit | navigation | `/activity` | 1 request(s) the page needs failed |
| crit | navigation | `/harnesses/health` | 3 request(s) the page needs failed |
| crit | navigation | `/live` | 1 request(s) the page needs failed |
| warn | navigation | `/` | The nav says "Home", the page says "Amr Abdel-Motaleb" |
| warn | navigation | `/config` | The nav says "Config", the page says "harnesses: Harnesses — the fleet deployment contract" |
| warn | navigation | `/contact` | The nav says "Contact", the page says "Let's Collaborate" |
| warn | navigation | `/desktop` | The page has no top heading |
| warn | organization | `/features` | 10.4 screens tall |
| warn | ui | `/activity` | 2 control(s) with no name |
| warn | ui | `/apps` | 10 error(s) in the browser console |
| warn | ui | `/config` | 18 control(s) with no name |
| warn | ui | `/costs` | "Chart" is an option in 2 different choices |
| warn | ui | `/costs` | "Table" is an option in 2 different choices |
| warn | ui | `/github` | 1 image(s) without alt text |
| warn | ui | `/harnesses/health` | 6 error(s) in the browser console |
| warn | ui | `/jobs` | 2 error(s) in the browser console |
| warn | ui | `/observe/index` | 2 error(s) in the browser console |
| warn | ui | `/observe/logs` | 12 error(s) in the browser console |
| warn | ui | `/observe/logs` | 2 control(s) with no name |
| warn | ui | `/observe/metrics` | 4 error(s) in the browser console |
| warn | ui | `/observe/traces` | 4 error(s) in the browser console |
| warn | ui | `/observe/traces` | 2 control(s) with no name |
| info | organization | `/containers` | took 9.2 s to settle |
| info | organization | `/costs` | 974 controls on one page |
| info | organization | `/deep-dive` | 252 controls on one page |
| info | organization | `/features` | 242 controls on one page |
| info | organization | `/github` | Heading levels skip from h1 to h3 |
| info | organization | `/github` | took 4.1 s to settle |
| info | organization | `/live` | took 15.6 s to settle |
| info | organization | `/observe/lines` | 9.8 screens tall |
| info | organization | `/observe/lines` | 230 controls on one page |
| info | organization | `/observe/traces` | 6.8 screens tall |
| info | organization | `/observe/traces` | 229 controls on one page |
| info | organization | `/prs` | Heading levels skip from h1 to h3 |
| info | organization | `/switches` | 7.5 screens tall |
| info | organization | `/work` | 423 controls on one page |
| info | organization | `nav: Fleet` | 13 pages in one section |
| info | organization | `nav: Harnesses` | 10 pages in one section |
