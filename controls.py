"""Serialize writes and use independent GATT reads to verify the mug's response."""
import asyncio
import math
import time

from ember_mug.data import Colour
from settings import MIN_TEMP_C, MAX_TEMP_C


class Controls:
    def init_controls(self):
        self.control_lock = asyncio.Lock()
        self.command_result = {}
        self._restore_led = None

    async def control(self, kind, value=None, request_id=None):
        mug = self.mug
        async with self.control_lock:
            def publish(state, text):
                self.command_result = {"id":request_id, "kind":kind, "state":state, "message":text, "ts":time.time()}
                self._render_later()

            if not self.connected or mug is None or mug is not self.mug or self.paused_until or self._stop.is_set():
                publish("failed", "Mug offline. Try again when connected.")
                return False
            publish("pending", "Checking mug…")
            try:
                async with asyncio.timeout(10):
                    if kind == "temperature":
                        message = await self._confirm_target(mug, value)
                    elif kind == "identify":
                        message = await self._flash(mug)
                    elif kind == "led":
                        colour = Colour(*value)
                        await mug.set_led_colour(colour)
                        observed = await mug.get_led_colour()
                        mug.data.led_colour = observed
                        if observed[:3] != colour[:3]:
                            raise ValueError("LED colour not confirmed.")
                        self.config["led_colour"] = None if tuple(value) == (255,255,255) else list(value)
                        self.profile.save()
                        message = "LED colour confirmed."
                    else:
                        raise ValueError("Unknown control.")
                    if self.mug is not mug or not self.connected:
                        raise ConnectionError
            except (ValueError, TypeError) as exc:
                publish("failed", str(exc))
                return False
            except Exception:
                publish("failed", "No confirmation from the mug. Refresh before retrying.")
                return False
            publish("confirmed", message)
            return True

    async def _confirm_target(self, mug, value):
        if not math.isfinite(value) or (value and not MIN_TEMP_C <= value <= MAX_TEMP_C):
            raise ValueError("Invalid temperature.")
        previous = mug.data.target_temp
        try:
            await mug.set_target_temp(value)
            # The library optimistically modifies data.target_temp during the write.
            for delay in (0, .25, .6):
                if delay:
                    await asyncio.sleep(delay)
                if self.mug is not mug or not self.connected:
                    raise ConnectionError
                observed = await mug.get_target_temp()
                if not math.isfinite(observed):
                    raise ValueError("Invalid reading from mug.")
                if abs(observed - value) <= .15:
                    break
        except BaseException:
            mug.data.target_temp = previous
            raise
        mug.data.target_temp = observed
        if abs(observed - value) > .15:
            raise ValueError("Target not accepted. Showing the mug’s actual setting.")
        return f"Confirmed {self.fmt_temp(observed)}" if observed else "Heating off confirmed."

    async def _flash(self, mug):
        original = await mug.get_led_colour()
        self._restore_led = original
        try:
            for _ in range(2):
                for colour in (Colour(32, 176, 255), Colour(255, 168, 40)):
                    await mug.set_led_colour(colour)
                    await asyncio.sleep(.32)
        finally:
            if self.connected and self.mug is mug:
                await mug.set_led_colour(original)
                if await mug.get_led_colour() == original:
                    self._restore_led = None
        if self._restore_led:
            raise ValueError("Could not restore the LED. Reconnect to retry.")
        return "Identification complete. LED restored."
