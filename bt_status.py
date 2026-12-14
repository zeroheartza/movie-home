"""
bt_status.py — ดูว่า BitTorrent / uTorrent กำลังโหลดอะไรอยู่ และอะไรโหลดเสร็จแล้ว
โดยอ่านไฟล์ resume.dat ของโปรแกรมโดยตรง (ไม่ต้องติดตั้ง library เพิ่ม)

วิธีใช้ (Windows):
    python bt_status.py
    python bt_status.py --dir "C:\\Users\\<you>\\AppData\\Roaming\\uTorrent"

หมายเหตุ: โปรแกรมจะเขียน resume.dat ทับเป็นระยะ (ไม่ใช่ real-time)
ตัวเลข % อาจช้ากว่าหน้าจอโปรแกรมเล็กน้อย
"""
import argparse
import datetime as dt
import os
import shutil
import sys
import tempfile


# ---------- bencode decoder ----------
def bdecode(data: bytes):
    def parse(i):
        c = data[i:i + 1]
        if c == b"i":
            end = data.index(b"e", i)
            return int(data[i + 1:end]), end + 1
        if c == b"l":
            i += 1
            out = []
            while data[i:i + 1] != b"e":
                v, i = parse(i)
                out.append(v)
            return out, i + 1
        if c == b"d":
            i += 1
            out = {}
            while data[i:i + 1] != b"e":
                k, i = parse(i)
                v, i = parse(i)
                out[k] = v
            return out, i + 1
        colon = data.index(b":", i)
        n = int(data[i:colon])
        start = colon + 1
        return data[start:start + n], start + n

    value, _ = parse(0)
    return value


def s(b, default=""):
    if isinstance(b, bytes):
        return b.decode("utf-8", errors="replace")
    return default if b is None else str(b)


# ---------- helpers ----------
def find_bt_dir(custom=None):
    if custom:
        return custom
    if os.environ.get("BT_DIR"):  # ใช้ใน Docker
        return os.environ["BT_DIR"]
    appdata = os.environ.get("APPDATA", "")
    for name in ("BitTorrent", "uTorrent"):
        p = os.path.join(appdata, name)
        if os.path.isfile(os.path.join(p, "resume.dat")):
            return p
    return None


def read_bencoded(path):
    # copy ก่อนอ่าน เผื่อโปรแกรมกำลังล็อกไฟล์อยู่
    with tempfile.TemporaryDirectory() as tmp:
        dst = os.path.join(tmp, "copy.dat")
        shutil.copy2(path, dst)
        with open(dst, "rb") as f:
            return bdecode(f.read())


def load_info(bt_dir, torrent_key):
    """ส่วน info ของไฟล์ .torrent ที่โปรแกรมเก็บสำเนาไว้ (None ถ้าอ่านไม่ได้)"""
    p = torrent_key if os.path.isabs(torrent_key) else os.path.join(bt_dir, torrent_key)
    try:
        with open(p, "rb") as f:
            return bdecode(f.read())[b"info"]
    except Exception:
        return None


def piece_count(bt_dir, torrent_key, info=None):
    """จำนวน piece จากไฟล์ .torrent"""
    info = info or load_info(bt_dir, torrent_key)
    return len(info[b"pieces"]) // 20 if info else None


def torrent_files(info, save_path):
    """path เต็มของทุกไฟล์ใน torrent
    (torrent ไฟล์เดียว: path ใน resume.dat คือตัวไฟล์เลย / หลายไฟล์: path คือโฟลเดอร์)"""
    if not info or not save_path:
        return []
    if b"files" not in info:
        return [save_path]
    return [os.path.join(save_path, *(s(p) for p in f[b"path"])) for f in info[b"files"]]


def percent_done(entry, total_pieces):
    have = entry.get(b"have")
    if not isinstance(have, bytes) or not have:
        return None
    got = sum(bin(byte).count("1") for byte in have)
    total = total_pieces or len(have) * 8  # ถ้าไม่มี .torrent ใช้ค่าประมาณ
    return min(100.0, got * 100.0 / total)


def human(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


def ts(t):
    return dt.datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M") if t else "-"


# ---------- library API ----------
def load_resume(bt_dir):
    """อ่าน resume.dat (ถ้าเสียจะลอง resume.dat.old)"""
    resume_path = os.path.join(bt_dir, "resume.dat")
    try:
        return read_bencoded(resume_path)
    except Exception as e:
        print(f"อ่าน resume.dat ไม่ได้ ({e}) ลองใช้ resume.dat.old", file=sys.stderr)
        return read_bencoded(resume_path + ".old")


def resume_keys(bt_dir=None, old=False):
    """ชื่อ .torrent ทั้งหมดใน resume.dat (หรือ resume.dat.old) — คืน set ว่างถ้าอ่านไม่ได้"""
    bt_dir = find_bt_dir(bt_dir)
    if not bt_dir:
        return set()
    try:
        data = read_bencoded(os.path.join(bt_dir, 'resume.dat.old' if old else 'resume.dat'))
    except Exception:
        return set()
    return {s(k) for k, v in data.items() if isinstance(v, dict) and k.endswith(b'.torrent')}


def get_torrents(bt_dir=None):
    """คืน list ของ dict ทุก torrent:
    key, name, path, pct, down, added, completed, finished,
    files (path เต็มของไฟล์ใน torrent — ว่างถ้าไม่มีสำเนา .torrent)
    """
    bt_dir = find_bt_dir(bt_dir)
    if not bt_dir:
        raise FileNotFoundError("ไม่พบ resume.dat — ลองระบุ --dir ให้ชี้ไปที่ %APPDATA%\\BitTorrent")

    rows = []
    for key, entry in load_resume(bt_dir).items():
        if not isinstance(entry, dict) or not key.endswith(b".torrent"):
            continue  # ข้าม .fileguard, rec ฯลฯ
        name = s(entry.get(b"caption")) or os.path.basename(s(key))
        completed_on = entry.get(b"completed_on", 0)
        info = load_info(bt_dir, s(key))
        pct = percent_done(entry, piece_count(bt_dir, s(key), info))
        path = s(entry.get(b"path"))
        rows.append({
            "key": s(key),
            "name": name,
            "path": path,
            "files": torrent_files(info, path),
            "pct": pct,
            "down": entry.get(b"downloaded", 0),
            "added": entry.get(b"added_on", 0),
            "completed": completed_on,
            "finished": bool(completed_on or (pct is not None and pct >= 100)),
        })
    return rows


# ---------- main ----------
def main():
    # ให้แสดงภาษาไทยได้ใน console ของ Windows โดยไม่ต้องตั้ง PYTHONIOENCODING
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", help="โฟลเดอร์ที่มี resume.dat")
    args = ap.parse_args()

    try:
        rows = get_torrents(args.dir)
    except FileNotFoundError as e:
        sys.exit(str(e))

    downloading = [r for r in rows if not r["finished"]]
    finished = [r for r in rows if r["finished"]]

    print(f"\n=== กำลังโหลด ({len(downloading)}) ===")
    for r in sorted(downloading, key=lambda r: r["pct"] or 0, reverse=True):
        pct = f"{r['pct']:5.1f}%" if r["pct"] is not None else "   ? %"
        print(f"[{pct}] {r['name']}  | โหลดแล้ว {human(r['down'])} | เพิ่มเมื่อ {ts(r['added'])}")

    print(f"\n=== โหลดเสร็จแล้ว ({len(finished)}) ===")
    for r in sorted(finished, key=lambda r: r["completed"], reverse=True):
        print(f"[ 100% ] {r['name']}  | เสร็จเมื่อ {ts(r['completed'])}")
        print(f"         -> {r['path']}")


if __name__ == "__main__":
    main()
