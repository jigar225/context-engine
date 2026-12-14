# Test `ctx` on my real project

Paste everything below into a **new chat**, opened in a project where you have worked with AI before.

---

You are testing a tool called `ctx` for me. It searches my past AI chats in this project (MCP tools `search_past_chats`, `list_past_chats`, `read_past_chat`). We want to know if it finds things that your normal memory does not.

Rules:
- Do not change any code or settings.
- The report must have **numbers and short comments only**. No chat text, no quotes, no names, no project name, no file paths, no secrets.
- Be honest. A bad result is useful. Do not guess an answer. Say "not found".
- Do not grade yourself. I mark what is right.

## Step 0: check the setup
Tell me if you can see the three tools. If not, stop and tell me.

## Step 1: get the questions from me
Ask me for **8 questions** about things we decided, asked or tried in past chats. Good ones:
- a limit, a format, a name, or a rule someone asked for
- why we chose A and not B
- an error we hit before and how we fixed it
- where we left off

Then **you** add 2 questions about things that never happened here (make them sound real). Do not tell me which 2 they are until Step 4.

Wait for my questions before you do anything else.

## Step 2: answer with memory only
Answer all 10 **without** the `ctx` tools and without running `ctx`. You may use what you normally have: instruction files, memory files, code, git history. Do not read raw chat log files.
Write down each answer before you go on.

## Step 3: answer again with `ctx`
Answer all 10 again using the `ctx` tools.
- For each answer, give the chat id, line number and the exact words.
- Check each quote: `ctx quote CHAT_ID LINE "exact words"`.
- This test chat is also saved, so the search can find it. Do not count anything from today's test.

## Step 4: let me mark them
Show one table: question, memory-only answer, `ctx` answer with its quote.
Now tell me which 2 were made up.
Ask me to mark every answer: **right**, **wrong**, or **not found**. For the 2 made-up ones, "not found" is the right answer.

## Step 5: write the report
Save `ctx-review.md` in my home folder (not inside the project):

```
ctx review
- ctx version: (git commit of the ctx folder)
- agent and model:
- computer: (macOS version, chip)
- meaning search installed: yes / no
- rough project size: (number of past chats, from `ctx stats`, numbers only)

Results (8 real questions)      memory only    ctx
  right
  wrong
  not found
Made-up questions (2): answered anyway      _ / 2      _ / 2
Quotes that passed the check: _ / _
Tool calls used with ctx:
Times ctx helped where memory did not:
Times ctx was wrong or misleading:

What was confusing or broken (short):
What I would change (short):
```

Show me the file so I can read it before I send it.

---

## Second test (2 minutes, you do this yourself)

This checks if the agent uses `ctx` **without being told**.

1. Open another new chat in the same project.
2. Give a normal small task that depends on something decided in an old chat. Do not mention past chats or `ctx`.
3. Watch: did it call `search_past_chats` before it changed code? Did it follow the old decision?

Add one line to `ctx-review.md`: `Unprompted: searched yes/no, followed the old decision yes/no`.
