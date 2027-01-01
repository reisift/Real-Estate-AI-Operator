# How to add an agent (a new employee)

How to add a new AI employee next to Atlas, Diggs, Reed, Roma, and Quinn. The example below hires **Casey**. Easiest way: tell your AI "Add a new employee named `<name>`, role `<role>`, following guides/HOW_TO_ADD_AN_AGENT.md." It does steps 1, 2 and 5. You do the chat part (step 3: a new bot on Discord, or just a channel on Slack).

Add a person when a job is big enough to deserve its own owner. Smaller capabilities are **skills** under an existing employee. Create one with [`HOW_TO_CREATE_A_SKILL.md`](HOW_TO_CREATE_A_SKILL.md), put an existing one on them with [`HOW_TO_ADD_A_SKILL.md`](HOW_TO_ADD_A_SKILL.md). Layers: [`HOW_THE_PIECES_FIT.md`](HOW_THE_PIECES_FIT.md).

**Three stages.** Know which one Casey is at before you promise anything:

| Stage | Has | Can do |
|---|---|---|
| Draft / chat-only | The template, no skills | Talk, use the brain pages, hand off to a teammate, and ask or give advice. Every account read is refused |
| Specialist | One or more skills, no `datasift-account` | Only what those skills do. Other questions about the account are refused |
| Business employee | `datasift-account` too (step 5) | Also read your account and preview changes |

---

## 1. Define the job and the learning goal

Ask the operator four questions before creating the employee. Reuse any answers they already gave you.

1. What role should this employee own? What should they pass to someone else?
2. What can they help you do today with the information and skills they have?
3. What question about your business should they help answer over time?
4. What evidence would show improvement, and who reviews a proposed change?

For example, a follow-up coach could help a lead manager review seller replies. The operator wants to know which follow-up questions lead to appointments. They will compare appointments per 100 eligible conversations, and check whether the same types of sellers were eligible.

Run this from the repo root in the project environment. Use a short lowercase ID for the folder. The display name can contain spaces. Keep the answers general enough to share with anyone who can read the repo.

```sh
python scripts/create_agent.py casey --display-name "Casey Lee" --role "Follow-up coach" --job "Review seller replies supplied in chat and suggest one question. Leave calls to the lead manager." --learn "Which follow-up questions lead to appointments?" --measure "Appointments per 100 eligible seller conversations, by question type." --reviewer "Sales lead"
```

The command uses the active agents directory (`AGENTS_DIR`, normally `agents/`) and the clean template. It refuses to replace existing files, and it refuses a stable id another employee already holds. A failed creation leaves the existing roster unchanged. Review these files before connecting chat.

| File under `agents/casey/` | What to review |
|---|---|
| `agent.yaml` | Role, job, name, channel, introduction and access settings. Edit the role or job here when responsibilities change. |
| `CLAUDE.md` | How Casey should talk, where the job stops and who takes over. |
| `brain/identity.yaml` | Stable `id` and reviewer. Keep `id` when the display name changes. |
| `brain/learning.md` | The business question, evidence of progress and reviewer. Change these as the business changes. |

Casey starts with chat only, zero automatic paid opens, no installed skills and no schedules. The command creates no chat accounts. Use the existing skill installer when you are ready. A role or learning goal never grants access.

The employee’s own prompt loads the role and job from the manifest alongside the learning page. The page stays outside the searchable company `brain/`. Anyone with file access can still read it. Keep credentials, customer details, individual records and performance logs out of this folder.

Five stores stay separate. Approved company pages live in `brain/`. Casey’s goal and reviewed notes stay in Casey’s folder and company-scoped store. A proposed lesson waits for review. Verified outcomes keep the evidence. Chat history is temporary and is not written into those stores.

A suggested lesson is proposed with the exact text, why it matters and the evidence. Ask the reviewer whether to remember that exact lesson. A refusal saves nothing. An approval copies only that stored lesson. Guesses, seller details, permissions, spending and business-rule changes are refused.

```sh
python scripts/review_lesson.py list
python scripts/review_lesson.py decide <proposal-id> approve --reviewer "Sales lead" --lesson "Exact proposed lesson"
python scripts/review_lesson.py decide <proposal-id> refuse --reviewer "Sales lead"
```

Review needs durable `DATABASE_URL` storage. In memory mode the queue lives only in the running process, so this command stops and says so. A restart clears an in-memory queue. Set `LEARNING_ACTOR` to the designated reviewer before listing or deciding. A missing or unrelated reviewer sees no pending lessons. The `--reviewer` flag alone is not authentication.

**Review in chat.** Set `LEARNING_REVIEWERS` in `.env` or Fly secrets to the reviewer's Discord or Slack user ID and the same reviewer name, for example `LEARNING_REVIEWERS=123456789012345678=Sales lead`. Separate several with `;`. Until it is set, nobody can approve lessons or save facts in chat. Casey posts the exact lesson, and the reviewer replies `yes` or `no`. Ask Casey to "review the next pending lesson" to pick one up later. To save a company fact directly, send `Remember that <fact>` as its own message. See [learning in chat](../reference/learning-integration.md).

**This sets a goal.** It does not collect outcomes, retrain a model or change a playbook. Ask Casey to review supplied evidence before suggesting a change. If outcomes are missing, Casey should tell you what is needed.

For an existing employee, keep their files in place. Run `python scripts/init_agent_brain.py` to add only a missing `brain/identity.yaml`. Review `role` and `job_for_operator` in their manifest. To opt in to a learning goal, create only the missing `brain/learning.md` from [the learning template](../templates/agent/brain/learning.md). Replace the three placeholders with approved answers. Leave any existing learning page intact. Employees without this page keep their prior prompt.

The team settings in `agent.yaml` are separate from the learning goal. For example, you can choose who speaks next and which shared Brain pages Casey loads.

```yaml
next_teammate: null          # who speaks after Casey in Hello World (null = last)
# practice: seller           # optional: training mode practices seller calls
model: claude-sonnet-5-5     # Chat, voice and routing use Anthropic. Skills pick their own.
brain: []
```

## 2. Platform touchpoints

| File | Change |
|------|--------|
| `agents/<previous>/agent.yaml` | Optional, to choose Casey's spot in Hello World. Point the previous speaker's `next_teammate` at `casey`, and set Casey's `next_teammate` to whoever followed them. The last intro line ("Casey, you're up.") is in each `introduction`, so update that text too. |
| `TEAM.md` | Add a row to **Employees**. Until you do, teammates still see Casey's name, role and job from `agent.yaml`. |
| `.env.example` + [`API_KEYS_AND_SECRETS.md`](API_KEYS_AND_SECRETS.md) | Discord only: add `DISCORD_BOT_TOKEN_CASEY` |
| `channels.yaml` | Optional: add Casey to any shared channel ([`HOW_TO_SET_UP_CHANNELS.md`](HOW_TO_SET_UP_CHANNELS.md)) |
| `supabase/schema.sql` | Add Casey to the `agents` seed |

`app/registry.py` auto-loads `agents/*/agent.yaml`. The folder name must match `name:`, and on Discord it also names the token (`agents/casey` reads `DISCORD_BOT_TOKEN_CASEY`). Casey joins the team chat automatically. No code changes are needed. `python scripts/check.py` confirms it's all wired.

Casey already has the shared agent logic. Text, voice, and the team room all pass through `app/scope.py` before a model answers, so an off-topic line gets a question instead of a lecture. Voice halt commands in `app/discord_gateway.py` include every folder under `agents/`. Do not paste either rule into `CLAUDE.md`.

The same goes for everything else shared. People can call Casey by `name:` or `display_name:` in text and voice. Casey can ask teammates for help, and they can ask Casey: `Casey, ask <teammate> for advice on ...` gets one combined answer. Delegated work and schedules are read-only with no spend, and Casey's own `assignments:` still apply. A newly built skill on Casey needs a reviewed read-only entry before teammates can delegate it. Training mode practices Casey's own job unless `agent.yaml` says `practice: seller`.

## 3. Chat

**Slack:** create `#casey` and type `/invite @AI Team` in it. That's it. The one app already posts as every employee.

**Discord:**

1. Create the bot exactly like the first five: [`HOW_TO_CREATE_THE_DISCORD_BOTS.md`](HOW_TO_CREATE_THE_DISCORD_BOTS.md) steps 1–2 (Message Content Intent on, same permissions). Files go to the original channel or thread.
2. Create `#casey` and invite the bot. Invite it to `#general` too for Hello World.
3. Paste the token into `.env` after `DISCORD_BOT_TOKEN_CASEY=`.
4. Cloud only: send it to Fly without printing it (this restarts the machines):
   - Windows: `Select-String -Path .env -Pattern '^DISCORD_BOT_TOKEN_CASEY=' | ForEach-Object { $_.Line } | fly secrets import -a <your-app>`
   - Mac: `grep '^DISCORD_BOT_TOKEN_CASEY=' .env | fly secrets import -a <your-app>`

## 4. Hello World

`hello world` / `meet the team` in the team chat starts with the team lead from `channels.yaml`, follows each `next_teammate`, then includes everyone else. Each agent posts its own `introduction` from `agent.yaml`. No LLM call, so it works before any skill exists. Keep each intro to one or two sentences: name, role, what they do today, then hand to `next_teammate`.

## 5. Give Casey the skills for the job

A new employee starts as a blank slate who can chat. **If Casey should answer from your DataSift account, add the shared reader first:**

```text
python scripts/install_skill.py datasift-account casey
python scripts/assignments.py accept casey/datasift-account
```

It reads and previews; it never commits a change from chat, and with `detail_opens_per_pull: 0` it opens no paid property detail without your confirm code. No new A/B test: it's the same skill the other five hold. Until this is done, don't write "looks up your leads" or anything like it in Casey's intro or `TEAM.md`.

Then the specialist work. Put a skill the team already has on Casey the same way, with Casey's own settings, or build one with [`HOW_TO_CREATE_A_SKILL.md`](HOW_TO_CREATE_A_SKILL.md), then put it on them with [`HOW_TO_ADD_A_SKILL.md`](HOW_TO_ADD_A_SKILL.md). Take one off with [`HOW_TO_REMOVE_A_SKILL.md`](HOW_TO_REMOVE_A_SKILL.md). Have one run on its own every day: [`HOW_TO_SCHEDULE_A_SKILL.md`](HOW_TO_SCHEDULE_A_SKILL.md).

## 6. Go live and prove it

Restart `python -m app.gateway`. In the cloud, `git push` (with [auto-deploy](HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md)) or `fly deploy --ha=false -a <your-app>`. Then:

- [ ] `python scripts/check.py` passes
- [ ] `GET /health` lists `casey` and its tools (Discord: the bot under `discord_bots`)
- [ ] A message in `#casey` gets a reply
- [ ] `hello world` in the team chat includes Casey in the right spot
- [ ] If scheduled: `run_schedule_now.py casey <skill>` posts in the schedule's channel
