# templates/demo/Dockerfile: the demo sandbox (constitution § 39, docs/DEMO.md).
#
# The room a repo's demo is recorded in: Playwright's own image (Node, Git and
# the browsers its scenarios drive) plus Python, a compiler and the small tools
# the commands on show call. tools/demo_sandbox.py builds it once per content
# hash and runs every scene in a throwaway container of it, with no credential,
# no network and no way back to the machine it runs on.
#
# Never published and never deployed: it exists on the machine that records, so
# the package lists stay in the layer rather than being cleaned up.
#   PACKAGES   more apt packages, from the manifest's `sandbox.packages`
#              (a Jekyll site: ruby-full)
FROM mcr.microsoft.com/playwright:v1.66.1-noble@sha256:6e4815b5ff11cda4a541946976a4d75be8ad3aa034198628327e1e251067d79e

RUN apt-get update && apt-get install -y --no-install-recommends \
      build-essential ca-certificates curl git jq python3 python3-dev python3-pip python3-venv ripgrep shellcheck webp

# What one repo adds is a layer of its own, so a new package does not install the rest again.
ARG PACKAGES=""
RUN if [ -n "$PACKAGES" ]; then apt-get update && apt-get install -y --no-install-recommends $PACKAGES; fi

# The browsers' version: the scenario runner installs the npm package that matches.
ENV DEMO_PLAYWRIGHT=1.66.1

# demo_sandbox.py runs it as the person who records; this is for a run by hand.
USER pwuser
