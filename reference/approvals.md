# Who approves what

Every write and every paid pull needs the operator's yes. This page says what counts as that yes, and where the code checks it. Read it before you reuse this execution path in another product.

| Action | What counts as approval | Checked in |
|---|---|---|
| Change a tag, list, preset, board, field, status or sequence | A yes to the exact question we posted (below), or a yes that names the previewed change. Anything else in the message ("but make it $150,000") saves nothing and needs a new preview and a new yes. The change sent has to be the one previewed | `app/jobs.py` `ask_approval`, `check_write_approval`, `clients/datasift_account.py` `_write` |
| Delete, or anything that can't be undone | The confirm code from its own preview, on a later message. A code approves its own change and nothing else, and one in a pasted quote doesn't count | `app/jobs.py` `_whole_yes`, `Account.run` |
| Paid property detail over the employee's limit | The confirm code, or the operator approving usage | `Account.detail_budget`, `Account.run` |
| A batch | A later message that is nothing but a yes to the whole plan, or its code. Anything else in it ("just the first ten", "run it by the team") starts nothing. One message starts one plan; with two waiting, only a code picks one, and the question says so. A code in a pasted quote doesn't count. A yes under a quote of a different amount or plan starts nothing, and the app asks about the current one. A different amount is a new plan and a new yes. The app writes the question from the saved plan (what, where, how many, the usage, the time and the code), and only that question counts, once all of it is posted. A plain yes has to be typed as the next thing said after it, by Discord or Slack's own order. After anything else is said there, it takes the code, a Discord reply to the question, or asking again. A yes that starts a job never also saves an account change | `app/batch.py` `ask`, `_consents`, `_quote_problem`, `approval_problem`, `start`, and `app/runner.py` `_permission` |
| Turn a sequence on | Its own preview and yes. A new one is always saved off | `clients/datasift_account.py` |
| Comps or rehab note on a record | The operator asking for that post, for that address, in the same message | `app/jobs.py` `approvals` |
| **Underwrite, buyer list, market analysis** | **The request itself** (below) | `app/jobs.py` `direct_grants` |
| A proposed lesson | The designated reviewer in `LEARNING_REVIEWERS` answering the delivered question with a yes, or a plain no to decline. See `reference/learning-integration.md` | `app/jobs.py` `lesson_answer`, `app/lesson_chat.py` `settle` |
| A direct Brain fact | An authorized sender's whole message explicitly asking to keep that exact fact | `app/lesson_chat.py` `brain_tool` |
| Anything on a schedule | Nothing does. Scheduled runs can't write or spend | `app/runner.py` |
| A teammate's request or handoff | Nothing does. It carries no permission | `app/jobs.py` `scoped_args`, `direct_grants` |

## A yes to an account change

**The question decides what a yes means.** After a preview, the agent calls `ask_approval` with the changes to ask about. The app writes the question from those exact changes and puts it last in the message: "Create the Alpha tag in DataSift?" Then "yes", "yea do that" or "go for it" approves those changes and no others. A question the agent types itself isn't an approval question, so a yes to it saves nothing. Neither does a tool call, a handoff or an agent saying "they approved it".

**A price-book yes counts the rows that change.** The question names how many rows change, the old and new rates, quantity or other estimate inputs even when the dollars stay flat, the initial quantity, unit and labor on a new item, any field that is added or removed, any derived tier rate that moves with them, and any recipe, interview or custom-item reset. A custom item is described from those stored inputs even when its key matches a tier name. A missing value is never shown as None. "Yes, save 1 price" saves nothing when a rate and a separate quantity, recipe or derived rate would both change. One new item is still one row. A replaced DataSift key is a new connection: estimates wait if this connection has no book and another book is on file, until the operator reconnects the key that saved it or approves starting this connection on the starter prices. A reply cannot prove the two keys are the same account, and prices are never copied from the operator or the machine.

**It counts only once it's posted.** The question opens when the whole message has gone out. A post that's waiting, failed or cut off opens nothing, and a preview that never arrived has to be previewed again.

**It gets one answer, from the person who was asked.** Their next message closes it, whatever it says. So does another answer posted after it, a newer preview, or a cancel. After a scheduled report in the same room or thread, a plain yes is taken as being about the report. The app asks again, and a Discord reply to the question or a yes that names the change still works. In a call the question is also posted in text, and the yes has to be typed.

**It can't reach a change they weren't talking about.** This covers a plain yes, a name and a code.

- **Late:** Discord and Slack number messages in order. A reply numbered before the preview or question approves nothing, even if it reaches us later. A long message counts from its last part, even when they reply to the first.
- **Replying to a message:** the reply is about the changes in that message. If one it asked about was replaced or canceled, nothing is saved, and the app asks about what's waiting now. "Yes, create the tag" on an old Alpha preview never creates the newer Delta tag. If the change is still waiting, the old question still works.
- **The newer question stays open.** An old reply doesn't use it up, and a good reply that's already in the queue still counts.

**A choice isn't a yes/no question.** "Do you mean the Alpha tag, the Alpha list, or both?" needs a full yes with a name, like "Yes, save the Alpha tag." A plain "yes" saves nothing. "The tag" saves nothing either: the agent asks "Create just the Alpha tag in DataSift?", and a plain yes answers that. "Yes, save both." works when those two are all that's waiting.

**They can also name it.** "Yes, create the Alpha tag." approves that one with no question open, once its preview was posted. What they say has to match the preview:

- **Type:** "the tag Bravo" saves nothing when Bravo is a list, and one mismatch holds the whole reply.
- **Action and direction:** with a rename from Warm Leads to Hot Leads waiting, "create it" and "rename Hot Leads to Warm Leads" save nothing.
- **Number:** "both" with three waiting saves nothing.
- **Name:** with a tag Alpha and a list Alpha waiting, "save Alpha" saves nothing, not even other things named with it.

**What they quote isn't what they say.** A line starting with `>`, everything after `>>>`, and a code block are someone repeating words. So is a yes that's all in single backticks. None of those can supply a yes, a name or a code. Their own words around the quote still count: "Yea do that." under a quoted question answers it, and goes to whoever asked. A quote can't move that yes to something else, though. Under a question that was replaced, one that fits an older change too, or only part of what we asked, nothing is saved and the app asks about what's waiting now. A "no" after `>>>` or in a code block still holds the save, because it may be theirs. The one place that reads this is `app/quotes.py`; new approval code should use it too.

**A code belongs to one change.** With a delete and a new list waiting, "Yes, code 4f2a1c" deletes and doesn't create the list. "Yes, create the list, code 4f2a1c" saves nothing, because the code is for the other one. "Yes, save both" without the code also saves nothing, not even the list. "Yes, save both, code 4f2a1c" does both.

The reply is read once, before the first write, and every write on that turn gets that answer. When a reply isn't clear, nothing is saved, the preview keeps waiting, and the app posts the question that's still open.

## The one that's different: underwrite

Asking Roma to underwrite an address, in the operator's own words, approves two things at once: spending property usage on the comps, and posting the note, the tags and (on full) the PDF to that record. "Don't post" or "don't spend" in the same message holds that part back. Asking for a buyer list or a market analysis approves its paid opens and posts nothing to DataSift.

"In the operator's own words" leaves out anything they quoted or pasted: lines starting with `>`, everything after `>>>`, code blocks, and a request or permission in quotation marks, single or double. A quoted request runs nothing. An address or place that only a quote names is asked about first, and one split across a quote doesn't count. "Don't post" and "don't spend" work the other way: they hold back wherever they are, quoted or not.

A refusal asks for nothing. "Don't post the underwrite for 12 Oak St" starts no underwrite, while "Underwrite 12 Oak St but don't post it" runs one and leaves the record alone. Spending and posting are read separately, so holding one back says nothing about the other. When a message brings up posting or usage without clearly saying yes or no ("maybe post it later"), nothing runs and the agent asks.

Asking to be asked isn't a yes. "Ask me before you spend anything", "wait for my approval before you underwrite it", "don't start until I say so" and "let me sign off first" leave that decision with the operator, before or after the request. What waits depends on what they named:

| They want to decide | What happens |
|---|---|
| Starting | Nothing runs. The agent says what it would do and asks one question. |
| Spending | No property usage is spent. An underwrite, a buyer list or a market analysis needs it, so the agent asks first. Comps and rehab can still run on free data. |
| Posting | The result comes back in the chat and nothing goes on the record. |

Somebody else's go-ahead waits the same way: "only if my manager approves", "check with my partner first". So does "I have not approved this yet". What the seller, the bank or the court still has to decide is about the deal, so it holds nothing unless they say "only".

"Only if it's free", "it must be free", "just the free data" and "my budget is zero" mean no spending. "My rehab budget is zero" is about the house and holds nothing. "Keep this in chat", "No changes to DataSift" and "don't touch the CRM" mean no note, tags or PDF. The yes has to name the request again ("Go ahead and underwrite 12 Oak St with credits, and post it"). A plain request with no condition still needs no second yes.

**A rule stays until they lift it.** "Ask me before you spend or post anything", sent on its own, holds for every later request, however much is said in between and through a restart. So do "Don't spend credits" and "Don't post to DataSift". One about a single job ("don't post it", "don't use credits on the buyer list") stays with that job. One that came with an underwrite, comps, rehab, buyer list or market request belongs to that request, unless they say "from now on".

| They say | What it does |
|---|---|
| "Go ahead and underwrite 12 Oak St" | A yes to that one job, spend and post. The rule stays for the next one. |
| "Go ahead and run comps on 44 Pine St. Underwrite 12 Oak St" | A yes to the comps on 44 Pine St only. The agent asks about 12 Oak St. |
| "I approve credits for the buyer list. Underwrite 12 Oak St" | A yes to spending on the buyer list only. |
| "Underwrite 12 Oak St, no need to ask me before posting it" | Not a yes to spending. The agent asks about the credits, and its question covers the post too. |
| "Go ahead and explain the filters", "I approve the tag", "What are my approved lists?" | Nothing. It's a yes to something else, or no yes at all. |
| "Go ahead from now on", "You don't have to ask me before you post anymore" | Lifts the rule, or the part they named. |

- **Which job a yes is for:** the work it names, or the work it's said with, at the address or place they named, and only the action they named. "Go ahead" with nothing after it counts when the message asks for one job. When it isn't clear which job a yes is for, the agent asks.
- **Whose it is:** the person who said it, in that room and thread. A second operator there isn't held by it and can't lift it.
- **Which account:** the rule follows the person to another DataSift account. Lifting it counts only for the account it was lifted on. Every request, preview and batch also keeps a one-way ID of the account it was asked on, never the key. If another account is connected by the time it would spend or post, nothing runs and the agent asks again.
- **Work that hasn't started:** a limit sent right after a request reaches it if it's still waiting to start. It takes a new yes after that. It can't call back work that's already running.
- **Handoffs and queued jobs** carry the rule, and the worker checks it again before it runs.
- **A batch** can still be sized under "ask me first", because sizing is free and the plan asks for a yes. "Don't spend anything" plans nothing.

Intake saves the rule in the same step as the message (`_rules` in `app/conversation.py`). `held_back` in `app/jobs.py` decides what still waits for each job, and everything that queues, runs, spends or posts asks it. `app/usage.py` applies the answer to every paid skill.

`app/quotes.py` finds what was quoted. `app/asks.py` works out what they asked for, turned down and limited. The first check, the queued job and the worker all use it for every skill, so a new one doesn't need its own rule.

That fits one company running its own team, where the person asking owns the account and the bill. `assignments:` still wins: `writes: false` or a lower `paid_opens_per_pull` holds whatever the message says.

**In a product where the person asking may not be the person who pays or owns the record, don't carry this over.** Require a separate approval for the spend and for each write: the note, the tags and the PDF. The boundary is `direct_grants` in `app/jobs.py`. It turns the request into two grants, `commit_map` (spend) and `post` (write). Its callers are `app/runner.py`, when the tool is called, and `branch` and `run_skill_job` in `app/jobs.py`, when the job is queued and again when it runs. To separate them:

1. Return no grants from `direct_grants` for a request that only asks for the numbers.
2. Preview each write with its exact content, and approve each one through the same path a tag or list change uses.
3. Split `post`. It covers the PDF, the note and the tags together today.

Nothing here changes how this starter works now.
