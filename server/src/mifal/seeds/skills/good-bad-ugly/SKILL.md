---
name: good-bad-ugly
description: Judge an idea, plan, feature, design or decision in three short lists - the good, the bad (costs you can see now and plan for) and the ugly (what bites later, is built into the idea, or is uncomfortable to say). Use it when someone asks for "the good, the bad and the ugly", an honest take, a gut check, pros and cons, or "what am I missing" before they commit to something, even if they don't name this skill.
license: MIT
version: 1.0.0
category: product
tags: [decision-making, critique, pros-and-cons, product-thinking]
---

# The good, the bad and the ugly

Give a quick, honest verdict on an idea in three short lists. The value of the format is the split between **bad** and
**ugly**. Most reviews mix them into one list of "cons", and the ugly items get lost among the ordinary costs. Keeping
them apart shows the person which problems they can plan for and which ones they would be signing up for.

## The three lists

**The good**: what the idea really gets right. Name specific strengths and why they matter here. This is not praise:
if the good is thin, the list is short.

**The bad**: real downsides you can see now. Each has a known shape: a cost, a limit, a dependency, a risk you can
estimate. Someone could put it on a todo list or in a budget, so the person can weigh it against the good and decide.

**The ugly**: the problems that are on nobody's list. An item is ugly when at least one of these holds:

- **It bites later.** It looks fine at the start and gets worse with time or use. By the time it shows, it is expensive
  to undo: lock-in, drift, upkeep that keeps growing, an early guess that hardens into the foundation.
- **It's built in.** No task fixes it; only changing the idea does.
- **It's uncomfortable to say.** The truth people step around: the real motive, the user who doesn't exist, an opinion
  dressed up as fact, the way the idea quietly changes what the product is.

### Telling bad from ugly

Ask of each item: *could someone fix or plan for this with a task, a budget line or a decision made today?* If yes, it
is bad. If fixing it means changing the idea itself, or nobody will notice until it is expensive to undo, it is ugly.

Severity is not the difference. A bad item can be huge (a year of work) and an ugly one can be small (a habit that
slowly rots). Don't move an item to the ugly list because it is serious, or keep it in bad because it is small.

The same topic often gives one of each:

| Bad | Ugly |
|---|---|
| It takes two weeks to build. | It takes two weeks every year to keep up, and nobody owns it. |
| The rewrite pauses new features for a quarter. | The people who know the old system will have moved on before the new one is as good. |
| The list of options needs curating. | The curated list is one person's taste, but it looks neutral, so people trust it as fact. |

## How to write it

- **Be specific to this idea.** If a line would be true of almost any idea ("needs testing", "adds complexity", "might
  have bugs"), cut it: it tells the person nothing.
- **One line per item**: a short phrase or sentence, with the reason after it when the reason isn't obvious. Aim for 3
  to 5 items a list. Don't pad: two strong items beat five weak ones. If there is honestly nothing ugly, say so in one
  line, but look hard first, because most ideas have something.
- **Check before you claim.** If you can see where the idea would live (a codebase, docs, the conversation so far), look
  before judging and tie items to what you found. Don't invent facts about tools, prices, projects or links; if you're
  not sure, say so or leave it out. A confident wrong item does more harm than a missing one.
- **Don't interview.** The person wants a verdict. If the idea is vague, state your assumption in one line and go on.
  Ask a question only when, without the answer, the lists would be guesses.
- **Plain and direct.** No praise before the lists and no hedging after them. Say uncomfortable things plainly and
  kindly: about the idea, not the person. Answer in the language the person used.

## Format

Use this layout:

```markdown
**The good**
- ...

**The bad**
- ...

**The ugly**
- ...

**Bottom line:** one sentence on the thing that decides whether it's worth doing.
```

If the person asks for only one part ("just the ugly"), give only that part. If they ask to go deeper on one item,
expand that item and don't redo the lists.

## Example

Idea: *"Let users log in with a magic link by email instead of a password."*

**The good**
- No passwords to store, leak or reset, which removes a whole class of support tickets.
- Signing up and logging in become the same single step.

**The bad**
- Emails arrive late or land in spam, so some logins will stall; it needs a resend button and a "check your spam" hint.
- Links need rate limits and a short expiry, or the login form becomes a way to spam people.
- Logging in on a phone when the email is open on a laptop is awkward.

**The ugly**
- The inbox becomes the password: anyone who gets into a user's email gets into your app, and you can't see or fix it.
- Login now depends on mail providers you don't control. When delivery to one of them breaks, those users are locked
  out, and it looks like your bug.
- Passwords are probably not why people leave. If this is about looking modern, it trades real reliability for a change
  no user asked for.

**Bottom line:** Worth it only with a fallback (a one-time code or a passkey) for when the email doesn't arrive.
