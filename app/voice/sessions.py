"""Which programs are making sound right now: the list Windows' volume mixer shows.

Used only by the experimental "Listen to" box (Developer debug). It asks Windows' audio service (WASAPI session
manager) for the audio sessions of every active playback device. A session carries a process id and a state
(playing or not), nothing else is read. The program name for each id comes from the Toolhelp process list that the
voice feature already uses (names only, no process handles). Nothing here opens another program, reads its memory
or looks into its files.

Never raises: any failure (not Windows, comtypes missing, the audio service not answering) gives an empty list and
the caller falls back to the built-in presets.
"""
from __future__ import annotations

import logging
import os
import sys
import threading

log = logging.getLogger(__name__)

AUDCLNT_SESSION_STATE_ACTIVE = 1
E_RENDER = 0
DEVICE_STATE_ACTIVE = 1
CLSCTX_ALL = 0x17
DEFAULT_TIMEOUT = 3.0  # seconds; the audio service normally answers in milliseconds
MAX_DEVICES = 16
MAX_SESSIONS = 256


def group_sessions(sessions, processes, own_pid: int | None = None) -> list[tuple[str, bool]]:
    """(exe, playing) per program, playing ones first, then by name.

    ``sessions`` is [(pid, playing)], ``processes`` is [(pid, parent pid, exe)] as ``capture.list_processes`` gives.
    Process id 0 (the system sounds) and this program itself are left out, and so is anything whose name is unknown
    (it ended in the meantime) or is not a plain ``name.exe``.
    """
    from .sources import valid_exe
    names = {pid: exe for pid, _ppid, exe in processes}
    found: dict[str, tuple[str, bool]] = {}
    for pid, playing in sessions:
        if not pid or pid == own_pid or pid not in names:
            continue
        exe = names[pid]
        if not valid_exe(exe):
            continue
        key = exe.lower()
        old = found.get(key)
        found[key] = (old[0] if old else exe, bool(playing) or bool(old and old[1]))
    return sorted(found.values(), key=lambda item: (not item[1], item[0].lower()))


_COM = None


def _com():
    """COM interfaces of the audio session manager (defined on first use, so comtypes is not imported when unused)."""
    global _COM
    if _COM is not None:
        return _COM
    import ctypes
    from ctypes import POINTER, c_int, c_uint32, c_void_p
    from ctypes import wintypes
    import comtypes
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

    class IAudioSessionControl(IUnknown):
        _iid_ = GUID("{F4B1A599-7266-4319-A8CA-E70ACB11E8CD}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetState", (["out"], POINTER(c_int), "pRetVal")),
            COMMETHOD([], HRESULT, "GetDisplayName", (["out"], POINTER(c_void_p), "pRetVal")),
            COMMETHOD([], HRESULT, "SetDisplayName", (["in"], c_void_p, "Value"), (["in"], c_void_p, "EventContext")),
            COMMETHOD([], HRESULT, "GetIconPath", (["out"], POINTER(c_void_p), "pRetVal")),
            COMMETHOD([], HRESULT, "SetIconPath", (["in"], c_void_p, "Value"), (["in"], c_void_p, "EventContext")),
            COMMETHOD([], HRESULT, "GetGroupingParam", (["out"], POINTER(GUID), "pRetVal")),
            COMMETHOD([], HRESULT, "SetGroupingParam", (["in"], POINTER(GUID), "Override"),
                      (["in"], c_void_p, "EventContext")),
            COMMETHOD([], HRESULT, "RegisterAudioSessionNotification", (["in"], c_void_p, "NewNotifications")),
            COMMETHOD([], HRESULT, "UnregisterAudioSessionNotification", (["in"], c_void_p, "NewNotifications")),
        ]

    class IAudioSessionControl2(IAudioSessionControl):
        _iid_ = GUID("{BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetSessionIdentifier", (["out"], POINTER(c_void_p), "pRetVal")),
            COMMETHOD([], HRESULT, "GetSessionInstanceIdentifier", (["out"], POINTER(c_void_p), "pRetVal")),
            COMMETHOD([], HRESULT, "GetProcessId", (["out"], POINTER(wintypes.DWORD), "pRetVal")),
            COMMETHOD([], HRESULT, "IsSystemSoundsSession"),
            COMMETHOD([], HRESULT, "SetDuckingPreference", (["in"], wintypes.BOOL, "optOut")),
        ]

    class IAudioSessionEnumerator(IUnknown):
        _iid_ = GUID("{E2F5BB11-0570-40CA-ACDD-3AA01277DEE8}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(c_int), "SessionCount")),
            COMMETHOD([], HRESULT, "GetSession", (["in"], c_int, "SessionCount"),
                      (["out"], POINTER(POINTER(IAudioSessionControl)), "Session")),
        ]

    class IAudioSessionManager(IUnknown):
        _iid_ = GUID("{BFA971F1-4D5E-40BB-935E-967039BFBEE4}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetAudioSessionControl", (["in"], c_void_p, "AudioSessionGuid"),
                      (["in"], wintypes.DWORD, "StreamFlags"),
                      (["out"], POINTER(POINTER(IAudioSessionControl)), "SessionControl")),
            COMMETHOD([], HRESULT, "GetSimpleAudioVolume", (["in"], c_void_p, "AudioSessionGuid"),
                      (["in"], wintypes.DWORD, "StreamFlags"), (["out"], POINTER(c_void_p), "AudioVolume")),
        ]

    class IAudioSessionManager2(IAudioSessionManager):
        _iid_ = GUID("{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetSessionEnumerator",
                      (["out"], POINTER(POINTER(IAudioSessionEnumerator)), "SessionEnum")),
            COMMETHOD([], HRESULT, "RegisterSessionNotification", (["in"], c_void_p, "SessionNotification")),
            COMMETHOD([], HRESULT, "UnregisterSessionNotification", (["in"], c_void_p, "SessionNotification")),
            COMMETHOD([], HRESULT, "RegisterDuckNotification", (["in"], c_void_p, "SessionID"),
                      (["in"], c_void_p, "duckNotification")),
            COMMETHOD([], HRESULT, "UnregisterDuckNotification", (["in"], c_void_p, "duckNotification")),
        ]

    class IMMDevice(IUnknown):
        _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
        _methods_ = [
            COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID), "iid"), (["in"], wintypes.DWORD, "dwClsCtx"),
                      (["in"], c_void_p, "pActivationParams"), (["out"], POINTER(c_void_p), "ppInterface")),
            COMMETHOD([], HRESULT, "OpenPropertyStore", (["in"], wintypes.DWORD, "stgmAccess"),
                      (["out"], POINTER(c_void_p), "ppProperties")),
            COMMETHOD([], HRESULT, "GetId", (["out"], POINTER(c_void_p), "ppstrId")),
            COMMETHOD([], HRESULT, "GetState", (["out"], POINTER(wintypes.DWORD), "pdwState")),
        ]

    class IMMDeviceCollection(IUnknown):
        _iid_ = GUID("{0BD7A1BE-7A1A-44DB-8397-CC5392387B5E}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(c_uint32), "pcDevices")),
            COMMETHOD([], HRESULT, "Item", (["in"], c_uint32, "nDevice"),
                      (["out"], POINTER(POINTER(IMMDevice)), "ppDevice")),
        ]

    class IMMDeviceEnumerator(IUnknown):
        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = [
            COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], c_int, "dataFlow"),
                      (["in"], wintypes.DWORD, "dwStateMask"),
                      (["out"], POINTER(POINTER(IMMDeviceCollection)), "ppDevices")),
            COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], c_int, "dataFlow"), (["in"], c_int, "role"),
                      (["out"], POINTER(POINTER(IMMDevice)), "ppEndpoint")),
            COMMETHOD([], HRESULT, "GetDevice", (["in"], c_void_p, "pwstrId"),
                      (["out"], POINTER(POINTER(IMMDevice)), "ppDevice")),
            COMMETHOD([], HRESULT, "RegisterEndpointNotificationCallback", (["in"], c_void_p, "pClient")),
            COMMETHOD([], HRESULT, "UnregisterEndpointNotificationCallback", (["in"], c_void_p, "pClient")),
        ]

    _COM = dict(comtypes=comtypes, ctypes=ctypes, GUID=GUID,
                IAudioSessionControl=IAudioSessionControl, IAudioSessionControl2=IAudioSessionControl2,
                IAudioSessionManager2=IAudioSessionManager2, IMMDeviceEnumerator=IMMDeviceEnumerator,
                CLSID_MMDeviceEnumerator=GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"))
    return _COM


def _read_sessions() -> list[tuple[int, bool]]:
    """[(pid, playing)] for every audio session on every active playback device (on a COM-initialised thread)."""
    c = _com()
    ct, ctypes_ = c["comtypes"], c["ctypes"]
    enumerator = ct.CoCreateInstance(c["CLSID_MMDeviceEnumerator"], c["IMMDeviceEnumerator"], ct.CLSCTX_INPROC_SERVER)
    devices = enumerator.EnumAudioEndpoints(E_RENDER, DEVICE_STATE_ACTIVE)
    found: list[tuple[int, bool]] = []
    manager_iid = c["IAudioSessionManager2"]._iid_
    for d in range(min(int(devices.GetCount()), MAX_DEVICES)):
        try:
            device = devices.Item(d)
            raw = device.Activate(ctypes_.byref(manager_iid), CLSCTX_ALL, None)
            manager = ctypes_.cast(raw, ctypes_.POINTER(c["IAudioSessionManager2"]))
            sessions = manager.GetSessionEnumerator()
            for s in range(min(int(sessions.GetCount()), MAX_SESSIONS)):
                try:
                    control = sessions.GetSession(s)
                    control2 = control.QueryInterface(c["IAudioSessionControl2"])
                    found.append((int(control2.GetProcessId()), int(control.GetState()) == AUDCLNT_SESSION_STATE_ACTIVE))
                except Exception:
                    log.debug("could not read one audio session", exc_info=True)
        except Exception:
            log.debug("could not read the audio sessions of one device", exc_info=True)
    return found


def _worker(out: list):
    """Runs on its own short-lived thread, with COM started for it."""
    c = None
    started = False
    try:
        sys.coinit_flags = 0  # COINIT_MULTITHREADED, as the capture thread
        c = _com()
        try:
            c["comtypes"].CoInitializeEx(c["comtypes"].COINIT_MULTITHREADED)
            started = True
        except OSError:
            pass  # already initialised on this thread in another mode: use it as it is
        out.extend(_read_sessions())
    except Exception:
        log.debug("could not list the audio sessions", exc_info=True)
    finally:
        if started and c is not None:
            try:
                c["comtypes"].CoUninitialize()
            except Exception:
                pass


def list_audio_programs(timeout: float = DEFAULT_TIMEOUT) -> list[tuple[str, bool]]:
    """(exe, playing) of the programs that have an audio session now; [] when it cannot be known."""
    if sys.platform != "win32":
        return []
    try:
        from . import capture
        out: list[tuple[int, bool]] = []
        thread = threading.Thread(target=_worker, args=(out,), name="audio-sessions", daemon=True)
        thread.start()
        thread.join(timeout)
        if thread.is_alive():
            log.debug("the audio service did not answer in %.1f s", timeout)
            return []
        return group_sessions(list(out), capture.list_processes(), os.getpid())
    except Exception:
        log.debug("could not list the programs with sound", exc_info=True)
        return []
