# How SiftDeep works

The address is already a record in DataSift. SiftFTM is what put it there. This app does not add properties.

Build path: [`guides/HOW_TO_CREATE_AN_APP.md`](../../../guides/HOW_TO_CREATE_AN_APP.md). `API.md` is here. This app still needs `clients/siftdeep.py`. Copy that client into the employee repo `clients/` folder before Diggs can call it. Prefer moving this app to its own project folder and adding that folder to the workspace.

1. An agent, or the page, puts one address or a list on the queue.
2. The worker claims the oldest waiting address. A second claim waits until that one finishes.
3. It finds that one record.
4. It runs county documents, then obituaries, then the person on the files, then relatives. Those four reads are still open.
5. It writes one breakdown. Without `--commit` the breakdown stays on the job. With `--commit` it is posted to the record's message board.

A PDF named in the job has no confirmed upload. This app has no attachment call. Use one authorized writer and verify the receipt for the correct record. The employee account client provides `upload-document` when the integration is built. Report a missing attachment separately from the board note.

## Setup

Own Fly app. `fly.toml` says `your-siftdeep` until you rename it. The page is `https://<that-name>.fly.dev`.

On this computer, `npm run dev` is the page at `http://localhost:5175` and the API at `http://localhost:8789`. That URL does not leave this computer.

The order is [`SETUP.md`](SETUP.md). Own Supabase project, then own Fly app. With the two Supabase keys empty, the queue is `server-data/jobs.json` on the machine running the API. With both set, the queue is `public.jobs` in that project.

1. `npm install` then `npm run dev`.
2. Create an agent key on the page. Copy it once into `.env` as `SIFTDEEP_API_KEY`.
3. Set `SIFTDEEP_URL` to the page the worker can reach.
4. Set `DATASIFT_API_KEY` to the account that already holds the records.
5. From this folder: `python src/worker.py` for one job. Add `--commit` to post the note. Add `--drain` to keep going until the queue is empty.

The worker is the machine that will open county sites. Fly holds the page. Supabase holds the queue.
