# Security policy

## Supported versions

Only the live timeline and the latest commit on `main` get security fixes.

## Reporting a vulnerability

Please report security problems privately, not in a public issue.

1. Go to the repository's **Security** tab and choose **Report a vulnerability**. This opens a private advisory that only the maintainer can see.
2. Describe the problem, the affected page or file, and how to reproduce it.

You should get a reply within 7 days. Once a fix is released, the advisory is published with credit to you, unless you'd rather stay anonymous.

## Scope

These are in scope:

- The live timeline at https://zakjrademacher.github.io/grid-weather/, including script injection.
- The code that fetches and prepares the data and serves the API, including anything that could expose an API key.
- Secrets or private data committed to the repository, the GitHub Actions workflows, and pinned dependencies.

Out of scope are problems in the public source data, GitHub itself, and disagreements about the analysis (open an issue for those).
