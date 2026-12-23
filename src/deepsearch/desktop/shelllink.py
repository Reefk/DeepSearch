"""Shortcut files (``.lnk``) and the Desktop and Start-menu folders, through the Windows API's
Unicode calls (ctypes, no extra library):

- the folders come from ``SHGetKnownFolderPath`` (the Desktop may be moved, e.g. by OneDrive);
- a shortcut is made by the Shell's ``IShellLinkW`` COM object and saved by its ``IPersistFile``;
  its app ID (``System.AppUserModel.ID``) is set through its ``IPropertyStore``. With the same ID
  as the running app, the taskbar shows the app under the shortcut's name and icon, not under
  the program that runs it (``pythonw.exe``).

Why not the simpler ``WScript.Shell`` (from PowerShell or VBScript): it saves a shortcut only if
its path fits the PC's code page, so a folder named in another alphabet (Greek on a Hebrew PC,
Hebrew on an English one) fails. These calls take any Unicode path.

COM objects are used through their method tables: each method is a numbered slot, in the order
of the Windows SDK headers (``ShObjIdl_core.h``, ``ObjIdl.h``).

Windows only: importing this module elsewhere fails (no ``OleDLL``).
"""

import ctypes
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Any

assert sys.platform == "win32", "deepsearch.desktop.shelllink is Windows-only"

# OleDLL: every call returns an HRESULT, and a failure raises OSError.
ole32 = ctypes.OleDLL("ole32")
shell32 = ctypes.OleDLL("shell32")

CLSCTX_INPROC_SERVER = 0x1
COINIT_APARTMENTTHREADED = 0x2
RPC_E_CHANGED_MODE = -2147417850  # COM already set up on this thread, in the other mode
STGM_READ = 0x0
MAX_PATH_CHARS = 32768

KNOWN_FOLDERS = {
    "Desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
    "Documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
    "Programs": "{A77F5D77-2E2B-44C3-A6A2-ABA601054A51}",  # the Start menu's Programs folder
    "Startup": "{B97D20BB-F46A-4C97-BA10-5E3608430854}",  # what Windows starts at sign-in
}
CLSID_SHELL_LINK = "{00021401-0000-0000-C000-000000000046}"
IID_SHELL_LINK_W = "{000214F9-0000-0000-C000-000000000046}"
IID_PERSIST_FILE = "{0000010B-0000-0000-C000-000000000046}"
IID_PROPERTY_STORE = "{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}"
PKEY_APP_USER_MODEL_ID = ("{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}", 5)  # System.AppUserModel.ID
VT_EMPTY, VT_LPWSTR = 0, 31

# Method slots. IUnknown: 0 QueryInterface, 2 Release.
QUERY_INTERFACE, RELEASE = 0, 2
# IShellLinkW
GET_PATH, SET_DESCRIPTION, SET_WORKING_DIRECTORY = 3, 7, 9
GET_ARGUMENTS, SET_ARGUMENTS, GET_ICON_LOCATION, SET_ICON_LOCATION, SET_PATH = 10, 11, 16, 17, 20
# IPersistFile
LOAD, SAVE = 5, 6
# IPropertyStore
GET_VALUE, SET_VALUE, COMMIT = 5, 6, 7


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", wintypes.DWORD)]


class PROPVARIANT(ctypes.Structure):
    """A property value: its type, then a union as wide as two pointers (only a string here)."""

    _fields_ = [
        ("vt", ctypes.c_ushort),
        ("reserved1", ctypes.c_ushort),
        ("reserved2", ctypes.c_ushort),
        ("reserved3", ctypes.c_ushort),
        ("pointer", ctypes.c_void_p),
        ("padding", ctypes.c_void_p),
    ]


ole32.CLSIDFromString.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(GUID)]
ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
ole32.CoUninitialize.argtypes = []
ole32.CoUninitialize.restype = None
ole32.CoCreateInstance.argtypes = [
    ctypes.POINTER(GUID), ctypes.c_void_p, wintypes.DWORD,
    ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p),
]  # fmt: skip
ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
ole32.CoTaskMemFree.restype = None
ole32.PropVariantClear.argtypes = [ctypes.POINTER(PROPVARIANT)]
shell32.SHGetKnownFolderPath.argtypes = [
    ctypes.POINTER(GUID), wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_void_p),
]  # fmt: skip


@dataclass(frozen=True, slots=True)
class LinkInfo:
    """What a shortcut file says (read back, for tests)."""

    program: str
    arguments: str
    icon: str
    icon_index: int
    app_id: str = ""


def known_folder(name: str) -> Path:
    """``Desktop``, ``Documents`` or ``Programs`` (the Start menu's) of the current user."""
    pointer = ctypes.c_void_p()
    shell32.SHGetKnownFolderPath(ctypes.byref(_guid(KNOWN_FOLDERS[name])), 0, None, pointer)
    try:
        return Path(ctypes.wstring_at(pointer.value or 0))
    finally:
        ole32.CoTaskMemFree(pointer)


def save_link(
    link: Path,
    *,
    program: Path,
    arguments: str,
    folder: Path,
    icon: Path,
    description: str,
    app_id: str = "",
) -> None:
    """Make (or replace) the shortcut ``link``. Raises ``OSError`` if Windows refuses."""
    with _com(), _shell_link() as shell_link:
        _call(shell_link, SET_PATH, [wintypes.LPCWSTR], str(program))
        _call(shell_link, SET_ARGUMENTS, [wintypes.LPCWSTR], arguments)
        _call(shell_link, SET_WORKING_DIRECTORY, [wintypes.LPCWSTR], str(folder))
        _call(shell_link, SET_ICON_LOCATION, [wintypes.LPCWSTR, ctypes.c_int], str(icon), 0)
        _call(shell_link, SET_DESCRIPTION, [wintypes.LPCWSTR], description)
        if app_id:
            with _interface(shell_link, IID_PROPERTY_STORE) as store:
                text = ctypes.create_unicode_buffer(app_id)
                value = PROPVARIANT(vt=VT_LPWSTR, pointer=ctypes.cast(text, ctypes.c_void_p))
                key = _app_id_key()
                _call(
                    store, SET_VALUE,
                    [ctypes.POINTER(PROPERTYKEY), ctypes.POINTER(PROPVARIANT)],
                    ctypes.byref(key), ctypes.byref(value),
                )  # fmt: skip
                _call(store, COMMIT, [])
        with _interface(shell_link, IID_PERSIST_FILE) as persist:
            _call(persist, SAVE, [wintypes.LPCWSTR, wintypes.BOOL], str(link), True)


def read_link(link: Path) -> LinkInfo:
    """What the shortcut ``link`` runs, its icon and its app ID."""
    with _com(), _shell_link() as shell_link:
        with _interface(shell_link, IID_PERSIST_FILE) as persist:
            _call(persist, LOAD, [wintypes.LPCWSTR, wintypes.DWORD], str(link), STGM_READ)
        program = ctypes.create_unicode_buffer(MAX_PATH_CHARS)
        _call(
            shell_link, GET_PATH,
            [wintypes.LPWSTR, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD],
            program, MAX_PATH_CHARS, None, 0,
        )  # fmt: skip
        arguments = ctypes.create_unicode_buffer(MAX_PATH_CHARS)
        _call(shell_link, GET_ARGUMENTS, [wintypes.LPWSTR, ctypes.c_int], arguments, MAX_PATH_CHARS)
        icon = ctypes.create_unicode_buffer(MAX_PATH_CHARS)
        index = ctypes.c_int()
        _call(
            shell_link, GET_ICON_LOCATION,
            [wintypes.LPWSTR, ctypes.c_int, ctypes.POINTER(ctypes.c_int)],
            icon, MAX_PATH_CHARS, ctypes.byref(index),
        )  # fmt: skip
        app_id = ""
        with _interface(shell_link, IID_PROPERTY_STORE) as store:
            value = PROPVARIANT()
            key = _app_id_key()
            _call(
                store, GET_VALUE,
                [ctypes.POINTER(PROPERTYKEY), ctypes.POINTER(PROPVARIANT)],
                ctypes.byref(key), ctypes.byref(value),
            )  # fmt: skip
            if value.vt == VT_LPWSTR and value.pointer:
                app_id = ctypes.wstring_at(value.pointer)
            ole32.PropVariantClear(ctypes.byref(value))
    return LinkInfo(program.value, arguments.value, icon.value, index.value, app_id)


# --- COM plumbing --------------------------------------------------------------------------------


def _guid(text: str) -> GUID:
    guid = GUID()
    ole32.CLSIDFromString(text, ctypes.byref(guid))
    return guid


@contextmanager
def _com() -> Iterator[None]:
    """COM set up on this thread for the calls inside, and taken down after if it was us."""
    try:
        ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED)
        ours = True
    except OSError as exc:
        if exc.winerror != RPC_E_CHANGED_MODE:
            raise
        ours = False  # already set up by someone else on this thread: usable as it is
    try:
        yield
    finally:
        if ours:
            ole32.CoUninitialize()


@contextmanager
def _shell_link() -> Iterator[ctypes.c_void_p]:
    pointer = ctypes.c_void_p()
    ole32.CoCreateInstance(
        ctypes.byref(_guid(CLSID_SHELL_LINK)),
        None,
        CLSCTX_INPROC_SERVER,
        ctypes.byref(_guid(IID_SHELL_LINK_W)),
        ctypes.byref(pointer),
    )
    try:
        yield pointer
    finally:
        _release(pointer)


def _app_id_key() -> PROPERTYKEY:
    fmtid, pid = PKEY_APP_USER_MODEL_ID
    return PROPERTYKEY(_guid(fmtid), pid)


@contextmanager
def _interface(obj: ctypes.c_void_p, iid: str) -> Iterator[ctypes.c_void_p]:
    """The same object seen through another of its interfaces (``QueryInterface``)."""
    pointer = ctypes.c_void_p()
    _call(
        obj, QUERY_INTERFACE,
        [ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)],
        ctypes.byref(_guid(iid)), ctypes.byref(pointer),
    )  # fmt: skip
    try:
        yield pointer
    finally:
        _release(pointer)


def _method(obj: ctypes.c_void_p, slot: int, result: Any, argtypes: list[Any]) -> Any:
    """Slot ``slot`` of the object's method table, as a callable taking the object first."""
    table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    prototype = ctypes.WINFUNCTYPE(result, ctypes.c_void_p, *argtypes)
    return prototype(table[slot])


def _call(obj: ctypes.c_void_p, slot: int, argtypes: list[Any], *args: Any) -> None:
    """Call a method that returns an HRESULT; a failure raises ``OSError``."""
    _method(obj, slot, ctypes.HRESULT, argtypes)(obj, *args)


def _release(obj: ctypes.c_void_p) -> None:
    if obj.value:
        _method(obj, RELEASE, wintypes.ULONG, [])(obj)
