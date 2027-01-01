# Spec: comment-agent, version one

## Problem

I publish videos and want to answer the comments under them. Writing every reply from scratch takes time. Letting a program answer alone is
not acceptable: comments come from strangers, a model can be talked into anything, and a bad reply goes out under my name.

## Solution

A small program on my own computer. It collects the open comments of one channel and has a small model draft a reply to each. I read the
drafts on a local page, change them if I like, and send them one click at a time. Only the drafting uses AI. Everything that protects me is
ordinary code.

## Words we use

- **Comment**: a top-level comment under one of the channel's videos.
- **Open**: not written by the channel, not answered by the channel, and not dismissed by me.
- **Draft**: text the model suggests. Never sent on its own.
- **Check**: the rules every reply must pass, whoever wrote it.
- **Reply**: text that passed the check and that I sent.
- **Unclear**: a reply that was started, but nobody knows whether it arrived.
- **Persona**: a text file that describes the voice of the drafts.
- **Desk**: the part of the program that collects, drafts and sends.

## User stories

1. As a stranger, I want to run the program with sample comments and no account, so that I can judge it in under 15 minutes.
2. As the owner, I want to see all open comments with their video titles, so that I know what waits for me.
3. As the owner, I want every open comment to get a draft without asking for it, so that I only have to read.
4. As the owner, I want to describe the voice in a file, so that the drafts sound like my channel.
5. As the owner, I want the model to say "skip" or "this one is for you", so that it does not invent an answer it does not have.
6. As the owner, I want to change a draft before sending it, so that the last word is mine.
7. As the owner, I want one click to send one reply, so that nothing goes out by accident.
8. As the owner, I want a refused reply to stay on the page with the reason, so that I can correct it.
9. As the owner, I want to dismiss a comment, so that it does not come back.
10. As the owner, I want the program to find out by itself whether an unclear reply arrived, and to ask me only if it cannot tell, so that
    nobody is answered twice and I rarely have to look.
11. As the owner, I want to see what the drafts cost, so that there are no surprises.
12. As a commenter, I want my name and my words not to end up in a public repository, a log file or a trace.

## Decisions

### Collecting and drafting

- One running copy serves one channel and one persona. A second copy refuses to start.
- The comments come from YouTube only when I start the program with `--youtube`. I sign in on Google's page in the browser. Whoever signs in
  decides which channel it is.
- Without `--claude`, real comments get no draft, and I write the replies myself. The prepared answers fit only the sample comments.
- The program collects comments when it starts and when I press "Refresh". There is no timer for new comments.
  The page is there from the first moment and says when drafts are still being written.
- Each open comment without a draft then gets one, at most 20 per round. The page says how many are left.
- One model call per comment. The model gets the persona, the video title and the comment, but not the commenter's name. It has no tools,
  files or logins.
- The model answers with one of three results: a reply, "skip", or "this one is for you".
- A draft that fails the check is not shown as a draft. The page shows the reason, and I can write my own reply.
- If a model call fails, that comment says so. The other comments are not affected, and the next "Refresh" tries again.
  Comments that failed before wait behind the others.
- The model is Claude Haiku 5.5, called through Anthropic's Python package. It is used only when I start the program with `--claude`.
  Otherwise prepared answers are used, which cost nothing.
- The page shows what each comment has cost and the total. An answer that is not usable counts too, because it is usually
  billed. A call without any answer, for example after a timeout, has no known cost and is missing from the total.

### The check

- One line, at most 200 characters, not empty. No links, @names, phone numbers or hidden characters.
- When in doubt it refuses. A simple file name such as README.md is not a link.
- There are no exceptions: the same check applies to the model's text and to mine.

### Sending

- There is exactly one way to send, and the check sits inside it. The platform accepts only a checked reply, not plain text.
- Order of a send: check the text, look on the platform whether the channel has already answered, record "sending", post, record "sent".
- If the platform clearly says no, the comment is open again and shows the reason. For YouTube, only the reasons on a fixed list count as a
  clear no.
- After a timeout, a lost connection or a crash, the reply is unclear and its comment is locked. The program never sends it again by itself.
- 20 minutes later the program asks the platform's API whether the channel has answered the comment. The wait gives a new reply time to show
  up. This runs in the background while the program runs. After a restart, a look that is overdue happens at once.
  - A reply is there: the comment counts as sent.
  - No reply is there: the comment stays locked and the page asks me, because the platform may be holding the reply back.
  - The look itself fails: the program looks again 20 minutes later. Looking twice does no harm, sending twice does.
- I can look myself at any time and choose "It is there" or "It is not there". Only "It is not there" opens the comment again.
- A reply that is still being sent is not unclear yet, however long it takes. The page says so, and nobody can open its comment.
- The database holds at most one entry per comment. Two clicks at the same moment cannot both start a send.

### Data

- One SQLite file per channel on this computer: comment IDs, states, times, costs and unsent drafts.
- No names and no comment texts are stored. They live in memory while the program runs.
- A draft is deleted when its comment is sent, dismissed or answered elsewhere, or when the draft is 30 days old.
- What the program knows about a comment is deleted once the platform has not delivered it for 30 days, as YouTube's rules ask. Only the sum
  of the costs stays. This happens when comments are collected. Before each send, the program looks on the platform anyway.
  A locked comment is the exception: it stays until it is settled, so that nobody is answered twice.
- The database, my persona and all logins are ignored by git from the first commit. The repository contains an example persona.
- Logs contain states, times and costs. Never names, texts or tokens.

### The page

- It names the channel, counts what is open, locked and recently sent, and shows the total cost.
- It sorts the open comments by what I have to do: ready to send, for me to write, still without a draft, better skipped.
- Each comment links to its place on YouTube, so that I can look myself.
- It is reachable only from this computer.
- Another website open in my browser cannot make the page send something.
- Text from strangers and from the model is always shown as text, never run as code.

### Architecture

- The desk is given a platform, a drafter and the database when the program starts.
  Platform and drafter each have a fake and a real version behind the same small interface.
- Dependencies point inwards. These rules are checked by a tool (`import-linter`) in every pull request:
  1. The page talks to the desk and to nothing else of ours.
  2. The desk knows the interfaces of platform and drafter, but not YouTube and not Anthropic.
  3. The check depends on nothing else of ours.
  4. Only the start of the program knows the real versions.
- Every part of the program must be named in these rules, so that a new one cannot slip in unnoticed.

### Tools

Python 3.14, Flask, SQLite, uv, ruff (style), pyright (types), import-linter (architecture), pytest. Licence: MIT.

## What we test

A good test uses the program from outside and does not know how it is built. Expected results come from this document, not from the code.

1. **The local page**, with the desk and a real temporary database behind it, and a fake platform and a fake drafter at the edges. Most tests
   live here. This is where we prove that:
   - no hostile text reaches the platform, whoever wrote it
   - one click sends exactly one reply, and a second click sends nothing
   - an unclear reply stays locked, also after a restart
   - the look after 20 minutes marks a reply as sent only if it is there, and never sends anything
   - nothing is sent by starting, refreshing or drafting

   The tests set the clock themselves, so no test waits 20 minutes.
2. **The check**, with a list of invented hostile and harmless texts, because there are too many cases to run through the page.
3. **The real YouTube and Anthropic versions**, against recorded shapes of their answers with invented content. This catches wrong requests. It
   does not prove that the real services behave that way, so I also try each one once by hand.

No test posts to a real platform or calls a real model.

## Done

- I have answered five real YouTube comments through the program, and none of them twice.
- A stranger gets the sample running in under 15 minutes by following the README.

## Out of scope for version one

- Instagram and TikTok. They follow as their own tickets, through their official APIs. No browser automation.
- Several channels in one running copy.
- Follow-up comments inside a thread.
- Automatic sending, bulk sending and likes.
- Links in replies, also my own.
- A timer that looks for new comments.

## Not known yet

To be tried when I sign in to YouTube for the first time:

- Whether Google's "Personal" app type works with it if it is a brand account.
- YouTube's rules do not mention comment IDs. We treat them like all other data: 30 days at most, unless YouTube delivers them again.
