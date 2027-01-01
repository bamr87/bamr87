# Overview verification

HUB-126 and HUB-146 passed the [Overview scenario](../../verify/scenarios/overview-story.yml) at 1280×800 and 390×844 on 2027-01-01. The [runner report](report.json) includes the evaluated counts, step results and image paths.

## Published build

The earlier view counted unscored repositories as green, compared activity from all triggers with the scheduled cap and presented older budget warnings as current. The [desktop](desktop-overview-top.png) and [mobile](mobile-overview-top.png) views now show 5 green out of 33 scored and 12 unscored for the December 19 triage. Both projections retain their input dates. The runner checks the denominator against the state document, both dated charts, 168 configured schedule cells, the same number of grouped and flat findings, the freshness timeline and horizontal overflow.

The [desktop](desktop-overview-full.png) and [mobile](mobile-overview-full.png) full-page images show the pipeline and triage dates, the health inputs, the configured schedule cap and the ranked subset of findings. See the [Nodes checks](../nodes/README.md) for placement.

## Loopback console

A separate credential-free console read the newer local reports. The [status strip](console-overview-top.png) shows 16 green, 7 red, 11 amber and 12 unscored on January 1. The queue shows 20 of 54 findings. Both widths passed the same count and overflow checks. The unavailable billing meter left the Actions verdict unknown. The decision index was unavailable in the isolated process.

This pass performed no writes from the page. The [job outcome image](console-lever-job-pill.png) is earlier evidence of the job control. Authenticated actions and remote deployment were outside this test.
