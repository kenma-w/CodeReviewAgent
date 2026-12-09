"""Run with `uv run python -m app` from backend/ on Windows or Linux."""

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "app.asgi:app", host="127.0.0.1", port=8000, loop="app.core.event_loop:create_event_loop"
    )
