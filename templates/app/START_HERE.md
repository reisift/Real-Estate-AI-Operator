# App template

Start by filling in [how this app fits into SiftOS](SIFTOS.md). Explain the user goal, current capabilities and handoff before documenting installation.

## Run the Python API

From this folder and a fresh virtual environment, run `python -m pip install -r requirements.txt`, then `python -m unittest test_api -v` and `python -m uvicorn api:app --port 8799`. Open http://127.0.0.1:8799/docs for interactive examples and /openapi.json for the schema. This template implements only a public health check. Add authentication before exposing jobs. Keep browser automation, models, storage and provider adapters inside the app.

## Connect later

Copy this folder to a separate app project or to `SiftStack/apps/<App>/`. In the Operator repo, follow `guides/HOW_TO_CREATE_AN_APP.md`. Run `python -m unittest discover -s tests` in the template folder before adapting it. The tests use fake responses.

**Function:** one sentence. What this machine does. Leave the rest off.

The employees call this app through `clients/<app>.py`. After that file matches `API.md`, copy it into the employee repo's `clients/` folder. Discord agents cannot import this project at runtime.

Required here:

- `API.md`
- `clients/<app>.py`
- `.env.example` with `<APP>_URL` and `<APP>_API_KEY`
