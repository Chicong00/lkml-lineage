# Agent guidelines

## Before changing anything

- Read the [design doc](docs/README.md#designs) for the part you change, and update it in the same commit.
- [DEVELOPMENT.md](DEVELOPMENT.md) says how to set up, run and check.

## Looker rules

- **Never guess what LookML means.** Follow [Looker's documentation](https://docs.cloud.google.com/looker/docs) and link the page in [LookML rules](docs/designs/lookml-rules.md).
- If the documentation doesn't say, report it as `LKML-I001` or `LKML-I003` and add no link.
- Keyword lists live only in `looker_rules.py`, each with its page.

## Output

- State facts: changed, broken, affected, and the path. Don't explain or judge a change.
- The same input always gives the same output.
- Never print SQL from a project.

## Data

- Examples are made up. Never add LookML, names or SQL from a real project, even if changed.
- Nothing but `lkml-graph deps` may use the network.

## Branches

- Make big changes on their own branch and open a pull request.
- Never push to or merge into `main`; the owner reviews and merges.

## Checks

Run the [checks](DEVELOPMENT.md#checks) before you finish.
