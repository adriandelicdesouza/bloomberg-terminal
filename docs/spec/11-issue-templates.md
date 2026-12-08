# 11 Issue templates

Every issue in this repository has one of four shapes. Use the template for its shape, with the headings exactly as written, in this order. An agent can read any issue and know where to find Scope, Acceptance criteria and Depends on.

Rules for all shapes:
- Write what is known. If a section has nothing to say, write `None.`, not nothing.
- Link other issues as `#n`. Link spec sections as relative links, for example `docs/spec/01-decisions.md#o15`.
- Do not invent a decision. A decision issue states the question; the owner answers it.

## 1. Work task (`agent-ready`)

One agent, one PR. Used for bugs too: Context then holds the steps to reproduce.

```
## Context
Why this exists. For a bug: steps to reproduce, expected, actual.

## Scope
What to do, as a short list. Each item is checkable.

## Out of scope
What not to do, even if tempting.

## Files likely touched
Paths. Mark any path that is a guess with "(guess)".

## Acceptance criteria
Observable results, each one checkable.

## Tests required
Named tests or commands to run and their expected result.

## Depends on
Issue numbers that must be closed first, or `None.`

## Definition of done
Acceptance criteria met, tests green, PR opened as `<summary> (#n)` with `Closes #n`, spec updated if behaviour changed.
```

## 2. Decision (`needs-decision`)

Blocks any issue that depends on it. The owner answers it; an agent does not.

```
## Context
What is being decided and why now.

## Decision needed
The single question, ending with a question mark.

## Options
Each option as a short list item: what it means and what it costs.

## Recommendation
The option the agent would pick and the reason, or `None yet.`

## Consequences
What changes in code, data or docs for each option.

## Blocks
Issue numbers waiting on this decision.

## Decided
Blank until the owner answers. Then: the option chosen, date, and the spec anchor where it is recorded (D-number).
```

## 3. Milestone tracker

Pinned or listed per milestone in [10-milestones.md](10-milestones.md). The checkbox convention: a box is checked when its issue is closed.

```
## Issues in order
- [ ] #n title or short note

## Proposed (not in this milestone until approved)
- [ ] #n (needs-decision ...)

## Exit criteria
See the milestone section in 10-milestones.md.
```

## 4. Spec change

Use when the work is a change to `docs/spec/`. Use the work-task template, with Files likely touched listing the spec files, and Tests required naming the link check or `docs/DOC_GAPS.md` entry that proves it.

## Labels

- `agent-ready`: has a work-task body and no open `Depends on`.
- `needs-decision`: has a decision body.
- `area:*`: one per area (`engine`, `frontend`, `data`, `jobs`, `portfolio`, `forex`, `options`, `geometry`, `infra`, `ai`, `ci`).
- `migration`: moves code or data between repos.
