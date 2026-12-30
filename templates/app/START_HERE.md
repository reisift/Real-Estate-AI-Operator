# App template

Copy this folder to a separate app project or to `SiftStack/apps/<App>/`. In the Operator repo, follow `guides/HOW_TO_CREATE_AN_APP.md`. Run `python -m unittest discover -s tests` in the template folder before adapting it. The tests use fake responses.

**Function:** one sentence. What this machine does. Leave the rest off.

The employees call this app through `clients/<app>.py`. After that file matches `API.md`, copy it into the employee repo's `clients/` folder. Discord agents cannot import this project at runtime.

Required here:

- `API.md`
- `clients/<app>.py`
- `.env.example` with `<APP>_URL` and `<APP>_API_KEY`
