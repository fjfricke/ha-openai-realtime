"""OpenAI Realtime service that auto-reconnects a fresh session when the current
one closes — OpenAI's 60-minute max session duration, keepalive timeouts, or
transient network blips. Retries with backoff until the socket is truly back up.

Without this, the underlying pipecat receive loop simply ends when OpenAI closes
the session; ``self._websocket`` stays set, subsequent sends error, and the agent
goes silent until the container is restarted.
"""
import asyncio
import logging

from pipecat.services.openai.realtime.llm import OpenAIRealtimeLLMService

logger = logging.getLogger(__name__)


class ReconnectingOpenAIRealtimeLLMService(OpenAIRealtimeLLMService):
    """Drop-in replacement for OpenAIRealtimeLLMService that reconnects on close."""

    async def _receive_task_handler(self):
        # Normal receive loop; returns/raises when the OpenAI websocket closes.
        try:
            await super()._receive_task_handler()
        except Exception as e:  # noqa: BLE001
            logger.warning(f"realtime receive loop ended: {e}")

        if getattr(self, "_disconnecting", False):
            return

        # Retry reconnect until the websocket is genuinely reestablished.
        attempt = 0
        while not getattr(self, "_disconnecting", False):
            attempt += 1
            self._websocket = None
            self._api_session_ready = False
            logger.warning(
                f"🔄 OpenAI Realtime session down — reconnecting (attempt {attempt})..."
            )
            try:
                # On success, _connect() sets self._websocket and starts a fresh
                # receive task; session.created then re-applies tools/instructions.
                await self._connect()
            except Exception as e:  # noqa: BLE001
                logger.error(f"reconnect _connect raised: {e}")
            if self._websocket is not None:
                logger.info(
                    f"✅ Reconnected a fresh OpenAI Realtime session (attempt {attempt})"
                )
                return  # the new receive task takes over from here
            delay = min(30, 2 ** min(attempt, 5))
            logger.warning(f"reconnect attempt {attempt} failed; retrying in {delay}s")
            await asyncio.sleep(delay)
