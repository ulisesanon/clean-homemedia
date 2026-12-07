"""Response types shared by the streaming endpoints (videos and Live TV)."""

import contextlib

import anyio
from fastapi.responses import StreamingResponse


class ClosingStreamingResponse(StreamingResponse):
    """A StreamingResponse that always closes its data source when it ends.

    Starlette doesn't close the generator itself when a viewer disconnects
    while it's waiting to send; the generator's clean-up (closing the file,
    or the connection to a Live TV channel) would then wait for Python's
    garbage collector. This closes it right away, shielded so it completes
    even while the request is being cancelled (pattern from litellm's proxy;
    checked against Starlette 1.10's StreamingResponse code).
    """

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            close = getattr(self.body_iterator, "aclose", None)
            if close is not None:
                with anyio.CancelScope(shield=True), contextlib.suppress(Exception):
                    await close()
