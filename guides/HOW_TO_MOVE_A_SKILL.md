# How to move a skill to another employee

Hands a job from one employee to another, say Roma's Lead Management report going to Quinn. If both should do it, you want a second assignment instead: [`HOW_TO_ADD_A_SKILL.md`](HOW_TO_ADD_A_SKILL.md).

Easiest way: tell your AI "Move `<skill>` from `<old>` to `<new>` following guides/HOW_TO_MOVE_A_SKILL.md."

The skill itself doesn't change, so there's no new A/B test. Leave `Skills/<category>/<skill>/` alone, including the `agent:` line in `ab_cases.yaml`: editing it makes the benchmark stale.

---

1. **Add it to the new owner** with steps 1–4 of [`HOW_TO_ADD_A_SKILL.md`](HOW_TO_ADD_A_SKILL.md).
   - **Decide the access fresh.** Don't copy the old owner's `assignments:` line. Being allowed to write or spend was a decision about that employee. The new owner's paid opens never go above its own `detail_opens_per_pull`.
   - **Rewrite the instructions** for the new owner instead of pasting the old section. Names and handoffs inside it change ("Roma writes…").
2. **Try it.** Ask the new owner for it in their channel while the old one still has it. If it's wrong, remove it from the new owner; nothing else has changed.
3. **Finish what's open on the old owner.** A write it previewed, a queued job or the rest of a batch won't follow the skill. It stops when you take the skill away, and the new owner starts over with its own preview and approval.
4. **Take the schedule off the old owner, then write the new one.** Decide the time, channel and inputs for the new owner in its own `agent.yaml` ([`HOW_TO_SCHEDULE_A_SKILL.md`](HOW_TO_SCHEDULE_A_SKILL.md)). With both in place the report posts twice. A new schedule can fire the same day it's added, so if today's report already went out, make the switch after the time has passed by 2 hours.
5. **Remove it from the old owner:** [`HOW_TO_REMOVE_A_SKILL.md`](HOW_TO_REMOVE_A_SKILL.md), all of it.
6. **Check it:**

   ```text
   python scripts/assignments.py accept <new>/<skill> <old>/<skill>
   python scripts/check.py
   python scripts/run_schedule_now.py --list
   ```

   The first tests the new owner's copy and checks nothing on the old owner still needs it. The last shows the schedule under the new owner only.
7. **Cloud:** commit and `git push` (with [auto-deploy](HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md)), or `fly deploy --ha=false -a <your-app>`, then check `/health` lists the skill under the new owner.

Slack: one app posts for everyone. Discord: the new owner's bot needs **Attach Files** for reports and **Send Messages in Threads** to reply inside an existing thread.

**To undo a move,** put it in one commit and `git revert <commit>`. By hand, move it back the same way.
