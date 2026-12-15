"""Restrict a local file to the current account, including on NTFS."""
import os
import stat

if os.name == 'nt':
    import ctypes as ct
    from ctypes import wintypes as wt
    from functools import lru_cache

    adv = ct.WinDLL('advapi32', use_last_error=True)
    kernel = ct.WinDLL('kernel32', use_last_error=True)
    kernel.GetCurrentProcess.restype = wt.HANDLE
    adv.OpenProcessToken.argtypes = [wt.HANDLE, wt.DWORD, ct.POINTER(wt.HANDLE)]
    DACL = 4
    PROTECTED_DACL = 0x80000000

    def checked(ok):
        if not ok:
            raise OSError(ct.get_last_error(), 'Windows file security operation failed')

    @lru_cache(maxsize=1)
    def user_acl():
        token = wt.HANDLE()
        checked(adv.OpenProcessToken(kernel.GetCurrentProcess(), 8, ct.byref(token)))
        try:
            size = wt.DWORD()
            adv.GetTokenInformation(token, 1, None, 0, ct.byref(size))
            data = ct.create_string_buffer(size.value)
            checked(adv.GetTokenInformation(token, 1, data, size, ct.byref(size)))
            sid = wt.LPWSTR()
            checked(adv.ConvertSidToStringSidW(ct.c_void_p.from_buffer(data), ct.byref(sid)))
            try:
                return f'D:P(A;;FA;;;{sid.value})'
            finally:
                kernel.LocalFree(sid)
        finally:
            kernel.CloseHandle(token)


def protect(path):
    if os.name != 'nt':
        os.chmod(path, 0o600)
        return
    descriptor = ct.c_void_p()
    checked(adv.ConvertStringSecurityDescriptorToSecurityDescriptorW(user_acl(), 1, ct.byref(descriptor), None))
    try:
        checked(adv.SetFileSecurityW(os.fspath(path), wt.DWORD(PROTECTED_DACL | DACL), descriptor))
    finally:
        kernel.LocalFree(descriptor)


def is_private(path):
    if os.name != 'nt':
        return stat.S_IMODE(os.stat(path).st_mode) == 0o600
    size = wt.DWORD()
    adv.GetFileSecurityW(os.fspath(path), DACL, None, 0, ct.byref(size))
    data = ct.create_string_buffer(size.value)
    checked(adv.GetFileSecurityW(os.fspath(path), DACL, data, size, ct.byref(size)))
    text = wt.LPWSTR()
    checked(adv.ConvertSecurityDescriptorToStringSecurityDescriptorW(data, 1, DACL, ct.byref(text), None))
    try:
        return text.value.replace('D:PAI(', 'D:P(') == user_acl()
    finally:
        kernel.LocalFree(text)


def deepseek_key_file():
    from pathlib import Path
    if os.name != 'nt' or not os.getenv('LOCALAPPDATA'):
        raise OSError('Windows user profile unavailable')
    return Path(os.environ['LOCALAPPDATA']) / 'QiHuang-KG' / 'credentials' / 'deepseek.dpapi'


def dpapi(data, *, decrypt=False):
    """Encrypt or decrypt for this Windows user only. Never enable machine-wide access."""
    if os.name != 'nt':
        raise OSError('DPAPI requires Windows')

    class Blob(ct.Structure):
        _fields_ = [('size', wt.DWORD), ('value', ct.c_void_p)]

    crypt = ct.WinDLL('crypt32', use_last_error=True)
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    buf = ct.create_string_buffer(data)
    source = Blob(len(data), ct.addressof(buf))
    output = Blob()
    try:
        checked(fn(ct.byref(source), None, None, None, None, 1, ct.byref(output)))
        return ct.string_at(output.value, output.size)
    finally:
        ct.memset(buf, 0, len(buf))
        if output.value:
            ct.memset(output.value, 0, output.size)
            kernel.LocalFree(ct.c_void_p(output.value))
