"""ย้ายไฟล์/โฟลเดอร์ลงถังขยะ (กู้คืนได้)

- Windows: Recycle Bin ของระบบ ผ่าน SHFileOperationW
- Linux/Docker: ย้ายไปโฟลเดอร์ .trash ที่รากโฟลเดอร์หนัง (เช่น /data/movies/.trash) — ย้ายกลับเองได้
ลบได้เฉพาะของที่อยู่ "ข้างใน" โฟลเดอร์หนัง (MOVIE_DIRS / DOWNLOAD_DIR) เท่านั้น
"""
import datetime as dt
import os
import shutil

from .paths import root_of, to_local

IS_WINDOWS = os.name == 'nt'
TRASH_NAME = '.trash'


class TrashError(Exception):
    pass


def check_safe(path):
    """กันพลาดลบสิ่งที่ไม่ควรลบ — คืน (path ที่เปิดได้บนเครื่องนี้, โฟลเดอร์หนังที่มันอยู่)"""
    if not path:
        raise TrashError('path ว่าง')
    path = os.path.normpath(to_local(path))
    if not os.path.isabs(path):
        raise TrashError(f'path ไม่ถูกต้อง: {path!r}')
    root = root_of(path)
    if root is None or os.path.normcase(path).startswith(os.path.normcase(os.path.join(root, TRASH_NAME))):
        raise TrashError(f'ไม่ยอมลบ path นอกโฟลเดอร์หนัง: {path}')
    if not os.path.exists(path):
        raise TrashError(f'ไม่พบไฟล์/โฟลเดอร์: {path}')
    return path, root


def send_to_trash(path):
    path, root = check_safe(path)
    if IS_WINDOWS:
        _windows_recycle(path)
    else:
        dest_dir = os.path.join(root, TRASH_NAME, dt.datetime.now().strftime('%Y%m%d-%H%M%S'))
        os.makedirs(dest_dir, exist_ok=True)
        try:
            shutil.move(path, os.path.join(dest_dir, os.path.basename(path)))
        except OSError as e:
            raise TrashError(f'ย้ายลงถังขยะไม่สำเร็จ ({e})')
    if os.path.exists(path):
        raise TrashError('ย้ายลงถังขยะไม่ครบ — ไฟล์อาจถูกโปรแกรมอื่นเปิดใช้อยู่')


def _windows_recycle(path):
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ('hwnd', wintypes.HWND), ('wFunc', wintypes.UINT), ('pFrom', wintypes.LPCWSTR),
            ('pTo', wintypes.LPCWSTR), ('fFlags', ctypes.c_ushort), ('fAnyOperationsAborted', wintypes.BOOL),
            ('hNameMappings', ctypes.c_void_p), ('lpszProgressTitle', wintypes.LPCWSTR),
        ]

    FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 0x3, 0x4, 0x10, 0x40, 0x400
    op = SHFILEOPSTRUCTW(
        wFunc=FO_DELETE,
        pFrom=path + '\0',  # ต้องจบด้วย \0\0 (ctypes เติมอีกตัวให้)
        fFlags=FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_NOERRORUI | FOF_SILENT,  # ALLOWUNDO = ลงถังขยะ
    )
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if rc != 0 or op.fAnyOperationsAborted:
        raise TrashError(f'ย้ายลงถังขยะไม่สำเร็จ (code {rc:#x}) — ไฟล์อาจถูกโปรแกรมโหลดเปิดใช้อยู่')
