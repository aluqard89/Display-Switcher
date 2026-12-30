# SPDX-License-Identifier: GPL-3.0-only
"""Optional SDL2 gamepad polling. Steam Input keyboard mappings also work."""
import ctypes as C
import ctypes.util
import time

class Gamepads:
    def __init__(self):
        self.lib = None
        self.controllers = {}
        self.last_scan = 0
        self.previous = set()
        for candidate in ("libSDL2-2.0.so.0", "libSDL2.so", ctypes.util.find_library("SDL2-2.0")):
            if not candidate:
                continue
            try:
                self.lib = C.CDLL(candidate)
                break
            except OSError:
                pass
        if not self.lib:
            return
        try:
            self._bind("SDL_InitSubSystem", C.c_int, C.c_uint32)
            self._bind("SDL_QuitSubSystem", None, C.c_uint32)
            self._bind("SDL_SetHint", C.c_int, C.c_char_p, C.c_char_p)
            self._bind("SDL_NumJoysticks", C.c_int)
            self._bind("SDL_IsGameController", C.c_int, C.c_int)
            self._bind("SDL_GameControllerOpen", C.c_void_p, C.c_int)
            self._bind("SDL_GameControllerClose", None, C.c_void_p)
            self._bind("SDL_GameControllerGetAttached", C.c_int, C.c_void_p)
            self._bind("SDL_GameControllerGetButton", C.c_uint8, C.c_void_p, C.c_int)
            self._bind("SDL_GameControllerGetAxis", C.c_int16, C.c_void_p, C.c_int)
            self._bind("SDL_GameControllerUpdate", None)
            self._bind("SDL_JoystickGetDeviceInstanceID", C.c_int32, C.c_int)
            self.lib.SDL_SetHint(b"SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", b"1")
            if self.lib.SDL_InitSubSystem(0x00002000 | 0x00000200) != 0:
                self.lib = None
        except (AttributeError, OSError):
            self.lib = None

    def _bind(self, name, result, *args):
        f = getattr(self.lib, name)
        f.restype = result
        f.argtypes = args

    def poll(self):
        if not self.lib:
            return []
        self.lib.SDL_GameControllerUpdate()
        if time.monotonic() - self.last_scan > 1:
            self.last_scan = time.monotonic()
            for instance, handle in list(self.controllers.items()):
                if not self.lib.SDL_GameControllerGetAttached(handle):
                    self.lib.SDL_GameControllerClose(handle)
                    self.controllers.pop(instance)
            for i in range(max(0, self.lib.SDL_NumJoysticks())):
                instance = self.lib.SDL_JoystickGetDeviceInstanceID(i)
                if instance not in self.controllers and self.lib.SDL_IsGameController(i):
                    handle = self.lib.SDL_GameControllerOpen(i)
                    if handle:
                        self.controllers[instance] = handle
        held = set()
        for handle in self.controllers.values():
            for n, action in [(0,"accept"),(1,"back"),(11,"up"),(12,"down"),(13,"left"),(14,"right")]:
                if self.lib.SDL_GameControllerGetButton(handle, n):
                    held.add(action)
            x = self.lib.SDL_GameControllerGetAxis(handle, 0)
            y = self.lib.SDL_GameControllerGetAxis(handle, 1)
            if abs(x) > 18000 and abs(x) > abs(y):
                held.add("right" if x > 0 else "left")
            elif abs(y) > 18000:
                held.add("down" if y > 0 else "up")
        pressed = held - self.previous
        self.previous = held
        return [a for a in ("back", "up", "down", "left", "right", "accept") if a in pressed]

    def close(self):
        if self.lib:
            for handle in self.controllers.values():
                self.lib.SDL_GameControllerClose(handle)
            self.lib.SDL_QuitSubSystem(0x00002000 | 0x00000200)
            self.controllers.clear()
