import mimetypes
import os
import re
import subprocess
from collections import Counter

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.db.models import F, Q
from django.http import Http404, HttpResponse, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import subcat
from .downloads import add_download, downloader_alive, stop_and_forget
from .metadata import (TmdbError, apply_tmdb, find_video, list_videos, parse_name, tmdb_enabled, tmdb_search,
                       update_poster_from_video)
from .models import Download, Movie
from .paths import to_local
from .subtitles import decode_subtitle, describe, find_subtitles, to_vtt
from .sync import (BT_PREFIX, WEB_PREFIX, metadata_status, reset_metadata, sync_all,
                   sync_downloads, sync_if_changed)
from .trash import TrashError, send_to_trash
from .wiki import WikiError, current_be_year, thai_films

RANGE_RE = re.compile(r'bytes=(\d*)-(\d*)')
BROWSER_PLAYABLE = {'.mp4', '.m4v', '.webm', '.mov'}

TABS = [
    ('all', 'ทั้งหมด'),
    ('ready', 'พร้อมดู'),
    ('downloading', 'กำลังโหลด'),
]
SORTS = [
    ('new', 'เพิ่มล่าสุด'),
    ('title', 'ชื่อ ก-ฮ / A-Z'),
    ('year', 'ปีใหม่ → เก่า'),
    ('rating', '★ คะแนนสูงสุด'),
]


def _visible():
    return Movie.objects.filter(hidden=False, in_client=True, files_missing=False)


def _query(request, exclude):
    """query string ปัจจุบันโดยตัด key ที่ระบุออก (ใช้ต่อท้ายลิงก์ filter)"""
    params = request.GET.copy()
    params.pop(exclude, None)
    return params.urlencode()


def _genre_q(name):
    """genres เก็บแบบ 'A|B|C' — จับชื่อแนวเต็มเท่านั้น"""
    return (Q(genres=name) | Q(genres__startswith=f'{name}|')
            | Q(genres__endswith=f'|{name}') | Q(genres__contains=f'|{name}|'))


def movie_list(request):
    try:
        sync_if_changed()
    except Exception as e:
        messages.error(request, f'อัปเดตคลังไม่สำเร็จ ({e})')

    active = _visible()
    tab_qs = {
        'all': active,
        'ready': active.filter(finished=True),
        'downloading': active.filter(finished=False),
    }
    tab = request.GET.get('tab', 'all')
    movies = tab_qs.get(tab, active)

    q = request.GET.get('q', '').strip()
    if q:
        movies = movies.filter(Q(title__icontains=q) | Q(original_title__icontains=q) | Q(name__icontains=q))

    genres = Counter(g for m in movies for g in m.genre_list).most_common()
    genre = request.GET.get('genre', '')
    if genre:
        movies = movies.filter(_genre_q(genre))

    sort = request.GET.get('sort', 'new')
    order = {
        'title': ['title'],
        'year': [F('year').desc(nulls_last=True), 'title'],
        'rating': [F('rating').desc(nulls_last=True), 'title'],
    }.get(sort, [F('added_on').desc(nulls_last=True)])
    movies = movies.order_by(*order)

    busy, tmdb_error = metadata_status()
    return render(request, 'movies/list.html', {
        'movies': movies, 'tab': tab, 'q': q,
        'tabs': [(key, label, tab_qs[key].count()) for key, label in TABS],
        'genre': genre, 'genres': genres, 'genre_base': _query(request, exclude='genre'),
        'sort': sort, 'sorts': SORTS, 'sort_base': _query(request, exclude='sort'),
        'meta_busy': busy, 'tmdb_error': tmdb_error, 'tmdb_enabled': tmdb_enabled(),
        'no_dirs': not settings.MOVIE_DIRS,
    })


def _norm_title(text):
    return re.sub(r'[^a-z0-9ก-๙]', '', (text or '').lower())


def thai_movies(request):
    """หนังไทยจากวิกิพีเดียภาษาไทย ทีละปี (พ.ศ.) — แค่รายการพร้อมโปสเตอร์ ไม่ได้อยู่ในคลัง"""
    latest = current_be_year()
    try:
        year = int(request.GET.get('year', latest))
    except ValueError:
        year = latest
    year = max(2470, min(year, latest))

    try:
        films, error = thai_films(year), None
    except WikiError as e:
        films, error = [], str(e)
    # ปีปัจจุบันอาจยังไม่มีหน้า/หมวดหมู่ — ถ้าไม่ได้เลือกปีเอง ให้ถอยไปปีก่อน
    if not films and not error and 'year' not in request.GET and year == latest:
        year -= 1
        try:
            films = thai_films(year)
        except WikiError as e:
            error = str(e)

    # เรื่องที่มีในคลังแล้ว (เทียบชื่อไทย/อังกฤษ) กดแล้วไปหน้าดูหนังได้เลย
    owned = {}
    for pk, *names in _visible().values_list('pk', 'title', 'original_title'):
        for n in names:
            if _norm_title(n):
                owned.setdefault(_norm_title(n), pk)
    for f in films:
        f['movie_pk'] = owned.get(_norm_title(f['title'])) or owned.get(_norm_title(f['en_title']))

    return render(request, 'movies/thai.html', {
        'films': films, 'error': error, 'year': year,
        'recent_years': range(latest, latest - 12, -1),
        'all_years': range(latest, 2469, -1),
    })


def movie_detail(request, pk):
    movie = get_object_or_404(Movie, pk=pk)
    paths = list_videos(movie.path)
    videos = [{
        'idx': i,
        'name': os.path.basename(p),
        'size': os.path.getsize(p),
        'playable': os.path.splitext(p)[1].lower() in BROWSER_PLAYABLE,
    } for i, p in enumerate(paths)]
    try:
        current = videos[int(request.GET.get('v', 0))]
    except (ValueError, IndexError):
        current = videos[0] if videos else None
    if current:
        current['subs'] = []
        for sidx, s in enumerate(find_subtitles(movie.path, paths[current['idx']])):
            lang, label = describe(s)
            current['subs'].append({'sidx': sidx, 'lang': lang, 'label': label})
    guess_title, guess_year = parse_name(movie.name)
    return render(request, 'movies/detail.html', {
        'movie': movie, 'videos': videos, 'current': current, 'is_local': _is_local(request),
        'tmdb_enabled': tmdb_enabled(),
        'guess_title': movie.original_title or guess_title, 'guess_year': movie.year or guess_year or '',
    })


def _video_path(movie, idx):
    """path ของไฟล์วิดีโอลำดับ idx ของหนังเรื่องนี้ (เสิร์ฟได้เฉพาะไฟล์ใน path ของหนังเท่านั้น)"""
    videos = list_videos(movie.path)
    if not 0 <= idx < len(videos):
        raise Http404('ไม่พบไฟล์วิดีโอ')
    return videos[idx]


def stream_video(request, pk, idx):
    """ส่งไฟล์วิดีโอให้ <video> พร้อมรองรับ Range (เลื่อนกรอได้)"""
    path = _video_path(get_object_or_404(Movie, pk=pk), idx)
    size = os.path.getsize(path)
    ctype = mimetypes.guess_type(path)[0] or 'application/octet-stream'

    m = RANGE_RE.match(request.headers.get('Range', ''))
    if m and (m.group(1) or m.group(2)):
        if m.group(1):
            start = int(m.group(1))
            end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
        else:  # bytes=-N = N ไบต์สุดท้าย
            start, end = max(size - int(m.group(2)), 0), size - 1
        if start >= size or start > end:
            resp = HttpResponse(status=416)
            resp['Content-Range'] = f'bytes */{size}'
            return resp
        status = 206
    else:
        start, end, status = 0, size - 1, 200
    length = end - start + 1

    def chunks():
        with open(path, 'rb') as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                chunk = f.read(min(1 << 20, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    resp = StreamingHttpResponse(chunks(), status=status, content_type=ctype)
    resp['Content-Length'] = str(length)
    resp['Accept-Ranges'] = 'bytes'
    if status == 206:
        resp['Content-Range'] = f'bytes {start}-{end}/{size}'
    return resp


def _is_local(request):
    """คนที่ใช้เครื่องที่รันเซิร์ฟเวอร์เอง และเป็น Windows (ใน Docker เปิดไฟล์บนจอคอมไม่ได้)"""
    return os.name == 'nt' and request.META.get('REMOTE_ADDR') in ('127.0.0.1', '::1')


def _local_only(request):
    # เปิดไฟล์/โฟลเดอร์จะเกิดบนเครื่องที่รันเซิร์ฟเวอร์ จึงยอมเฉพาะคนที่ใช้เครื่องนี้เอง (มือถือกดไม่ได้)
    if not _is_local(request):
        raise PermissionDenied


@require_POST
def open_video(request, pk, idx):
    _local_only(request)
    movie = get_object_or_404(Movie, pk=pk)
    os.startfile(_video_path(movie, idx))
    messages.success(request, 'เปิดด้วยโปรแกรมเล่นวิดีโอแล้ว')
    return redirect(f"{reverse('movie_detail', kwargs={'pk': pk})}?v={idx}")


@require_POST
def open_folder(request, pk):
    _local_only(request)
    movie = get_object_or_404(Movie, pk=pk)
    target = find_video(movie.path) or to_local(movie.path)
    if not target or not os.path.exists(target):
        messages.error(request, f'ไม่พบไฟล์/โฟลเดอร์: {movie.path}')
    else:
        subprocess.Popen(f'explorer /select,"{target}"')
    return redirect('movie_detail', pk=pk)


# ---------- ซับ ----------
def subtitle(request, pk, idx, sidx):
    """ซับเป็น WebVTT (แปลงจาก SRT) — เสิร์ฟได้เฉพาะไฟล์ที่ find_subtitles หาเจอในโฟลเดอร์หนัง"""
    movie = get_object_or_404(Movie, pk=pk)
    subs = find_subtitles(movie.path, _video_path(movie, idx))
    if not 0 <= sidx < len(subs):
        raise Http404('ไม่พบไฟล์ซับ')
    return HttpResponse(to_vtt(subs[sidx]), content_type='text/vtt; charset=utf-8')


@require_POST
def subtitle_delete(request, pk, idx, sidx):
    """เอาซับออก (ย้ายไฟล์ลงถังขยะ) — ลบได้เฉพาะไฟล์ที่ find_subtitles หาเจอของหนังเรื่องนี้"""
    movie = get_object_or_404(Movie, pk=pk)
    subs = find_subtitles(movie.path, _video_path(movie, idx))
    if not 0 <= sidx < len(subs):
        raise Http404('ไม่พบไฟล์ซับ')
    _, label = describe(subs[sidx])
    try:
        send_to_trash(subs[sidx])
        messages.success(request, f'เอาซับ "{label}" ออกแล้ว (ไฟล์อยู่ในถังขยะ กู้คืนได้)')
    except TrashError as e:
        messages.error(request, f'เอาซับออกไม่ได้: {e}')
    return redirect(f"{reverse('movie_detail', kwargs={'pk': pk})}?v={idx}")


MAX_SUB_UPLOAD = 5 * 1024 * 1024


@require_POST
def subtitle_upload(request, pk):
    """อัปโหลดไฟล์ซับ (.srt/.vtt) วางไว้ข้างไฟล์หนัง"""
    movie = get_object_or_404(Movie, pk=pk)
    try:
        idx = int(request.POST.get('v', 0))
    except ValueError:
        idx = 0
    back = f"{reverse('movie_detail', kwargs={'pk': pk})}?v={idx}"
    f = request.FILES.get('sub')
    ext = os.path.splitext(f.name)[1].lower() if f else ''
    if not f or ext not in ('.srt', '.vtt'):
        messages.error(request, 'กรุณาเลือกไฟล์ .srt หรือ .vtt')
        return redirect(back)
    if f.size > MAX_SUB_UPLOAD:
        messages.error(request, 'ไฟล์ใหญ่เกิน 5 MB — ไม่น่าใช่ไฟล์ซับ')
        return redirect(back)

    text = decode_subtitle(f.read()).replace('\r\n', '\n')
    if '-->' not in text:
        messages.error(request, f'"{f.name}" ไม่ใช่ไฟล์ซับ (ไม่พบเวลาแบบ 00:00:01,000 --> ...)')
        return redirect(back)

    video = _video_path(movie, idx)
    stem = os.path.splitext(os.path.basename(video))[0]
    base = os.path.join(os.path.dirname(video), f'{stem}.upload-{timezone.localtime():%Y%m%d%H%M%S}')
    target, n = base + ext, 1
    while os.path.exists(target):  # อัปโหลดหลายไฟล์ในวินาทีเดียวกัน ห้ามทับกัน
        n += 1
        target = f'{base}-{n}{ext}'
    try:
        with open(target, 'w', encoding='utf-8') as out:  # เก็บเป็น UTF-8 เสมอ
            out.write(text)
    except OSError as e:
        messages.error(request, f'บันทึกไฟล์ซับไม่ได้ ({e})')
        return redirect(back)
    _, label = describe(target)
    messages.success(request, f'เพิ่มซับ "{label}" แล้ว')
    return redirect(back)


def subcat_search(request, pk):
    """ซับจาก subtitlecat ตามชื่อหนัง (JSON ให้ modal เลือก)"""
    movie = get_object_or_404(Movie, pk=pk)
    query = movie.original_title or parse_name(movie.name)[0]
    try:
        return JsonResponse({'query': query, 'results': subcat.search(query, movie.year)})
    except Exception as e:
        return JsonResponse({'query': query, 'error': str(e), 'results': []}, status=502)


@require_POST
def subcat_install(request, pk):
    """เอาภาษาไทยของซับที่เลือกมาวางข้างไฟล์หนัง (มีไทยก็โหลด ไม่มีก็แปล)"""
    movie = get_object_or_404(Movie, pk=pk)
    url = request.POST.get('url', '')
    if not url.startswith(subcat.BASE + '/subs/'):
        return JsonResponse({'error': 'ลิงก์ซับไม่ถูกต้อง'}, status=400)
    try:
        idx = int(request.POST.get('v', 0))
    except ValueError:
        idx = 0
    video = _video_path(movie, idx)
    try:
        srt, method = subcat.thai_srt(url)
    except Exception as e:
        return JsonResponse({'error': f'โหลด/แปลซับไม่สำเร็จ ({e})'}, status=502)

    sub_id = re.search(r'/subs/(\d+)/', url).group(1)
    target = os.path.join(os.path.dirname(video),
                          f'{os.path.splitext(os.path.basename(video))[0]}.th.subtitlecat-{sub_id}.srt')
    try:
        with open(target, 'w', encoding='utf-8') as f:
            f.write(srt)
    except OSError as e:
        return JsonResponse({'error': f'บันทึกไฟล์ซับไม่ได้ ({e})'}, status=500)
    return JsonResponse({'ok': True, 'method': method, 'file': os.path.basename(target)})


# ---------- ข้อมูลหนัง / โปสเตอร์ ----------
def tmdb_lookup(request, pk):
    """JSON: ผลค้น TMDB ให้เลือกเรื่องที่ถูก"""
    get_object_or_404(Movie, pk=pk)
    if not tmdb_enabled():
        return JsonResponse({'error': 'ยังไม่ได้ใส่ TMDB_API_KEY ในไฟล์ .env', 'results': []}, status=400)
    q = request.GET.get('q', '').strip()
    year = request.GET.get('year', '').strip()
    try:
        return JsonResponse({'results': tmdb_search(q, int(year) if year.isdigit() else None)})
    except TmdbError as e:
        return JsonResponse({'error': str(e), 'results': []}, status=502)


@require_POST
def tmdb_set(request, pk):
    movie = get_object_or_404(Movie, pk=pk)
    try:
        ok = apply_tmdb(movie, int(request.POST.get('tmdb_id', '')))
    except ValueError:
        ok = False
    except TmdbError as e:
        messages.error(request, str(e))
        return redirect('movie_detail', pk=pk)
    if ok:
        messages.success(request, f'อัปเดตข้อมูลเป็น "{movie.display_title}" แล้ว')
    else:
        messages.error(request, 'ดึงข้อมูลเรื่องนี้จาก TMDB ไม่ได้')
    return redirect('movie_detail', pk=pk)


@require_POST
def refetch(request, pk):
    """หาข้อมูลจาก TMDB ใหม่ (ชื่อเดาจากไฟล์) หรือถ้าไม่มี TMDB ก็ตัดเฟรมใหม่"""
    movie = get_object_or_404(Movie, pk=pk)
    if tmdb_enabled():
        reset_metadata(movie)
        messages.success(request, 'กำลังหาข้อมูลใหม่เบื้องหลัง — รีเฟรชหน้านี้อีกครั้งในไม่กี่วินาที')
    elif update_poster_from_video(movie, force=True):
        messages.success(request, 'ตัดเฟรมจากวิดีโอเป็นโปสเตอร์แล้ว')
    else:
        messages.error(request, 'ตัดเฟรมไม่สำเร็จ (ต้องมี ffmpeg) — ลองอัปโหลดโปสเตอร์เอง')
    return redirect('movie_detail', pk=pk)


@require_POST
def upload_poster(request, pk):
    movie = get_object_or_404(Movie, pk=pk)
    f = request.FILES.get('poster')
    if not f or not (f.content_type or '').startswith('image/'):
        messages.error(request, 'กรุณาเลือกไฟล์รูปภาพ')
        return redirect('movie_detail', pk=pk)
    if movie.poster:
        movie.poster.delete(save=False)
    movie.poster.save(f'upload-{movie.pk}{_ext(f.name)}', ContentFile(f.read()), save=False)
    movie.poster_source = Movie.POSTER_UPLOAD
    movie.save()
    messages.success(request, 'อัปโหลดโปสเตอร์แล้ว')
    return redirect('movie_detail', pk=pk)


def _ext(name):
    ext = ('.' + name.rsplit('.', 1)[-1].lower()) if '.' in name else '.jpg'
    return ext if ext in {'.jpg', '.jpeg', '.png', '.webp', '.gif'} else '.jpg'


# ---------- อัปเดต / ลบ ----------
@require_POST
def sync(request):
    try:
        r = sync_all()
    except Exception as e:
        messages.error(request, f'อัปเดตคลังไม่สำเร็จ ({e})')
    else:
        msg = f"อัปเดตแล้ว: {r['total']} เรื่อง (ในโฟลเดอร์หนัง {r['folders']}"
        msg += f", ใน BitTorrent {r['bt']})" if settings.BT_SYNC else ')'
        messages.success(request, msg)
    return redirect(request.POST.get('next') or 'movie_list')


@require_POST
def delete_movie(request, pk):
    """ย้ายไฟล์หนังลงถังขยะ แล้วเอาออกจากคลัง"""
    movie = get_object_or_404(Movie, pk=pk)
    path = movie.path
    if movie.key.startswith(WEB_PREFIX):  # โหลดผ่านเว็บ: ให้ตัวโหลดปล่อยไฟล์ก่อน
        d = Download.objects.filter(info_hash=movie.key[len(WEB_PREFIX):]).first()
        if d and not stop_and_forget(d):
            messages.error(request, 'ตัวโหลดยังไม่ปล่อยไฟล์ ลองกดลบอีกครั้ง')
            return redirect('movie_detail', pk=pk)

    trashed = False
    if path and os.path.exists(to_local(path)):
        try:
            send_to_trash(path)
            trashed = True
        except TrashError as e:
            hint = ' — ลอง Remove torrent ใน BitTorrent ก่อนแล้วกดลบอีกครั้ง' if movie.key.startswith(BT_PREFIX) else ''
            messages.error(request, f'{e}{hint}')
            return redirect('movie_detail', pk=pk)

    title = movie.display_title
    if movie.key.startswith(BT_PREFIX):
        movie.hidden = True  # torrent ยังอยู่ใน BitTorrent — ซ่อนไว้ ไม่งั้น sync รอบหน้าจะกลับมา
        movie.save(update_fields=['hidden', 'updated_at'])
    else:
        for f in (movie.poster, movie.backdrop):
            if f:
                f.delete(save=False)
        movie.delete()
    sync_downloads()

    msg = f'ลบ "{title}" แล้ว' + (' (ไฟล์อยู่ในถังขยะ กู้คืนได้)' if trashed else '')
    if movie.key.startswith(BT_PREFIX):
        msg += ' — อย่าลืมกด Remove torrent นี้ใน BitTorrent ด้วย'
    messages.success(request, msg)
    return redirect('movie_list')


# ---------- ดาวน์โหลด ----------
def downloads_page(request):
    return render(request, 'movies/downloads.html', {'download_dir': settings.DOWNLOAD_DIR})


def downloads_status(request):
    """สถานะทุก torrent ของตัวโหลด (หน้าเว็บดึงทุก 2 วิ)"""
    sync_downloads()
    movies = {m.key: m.pk for m in Movie.objects.filter(key__startswith=WEB_PREFIX)}
    items = [{
        'id': d.pk,
        'name': d.name or d.info_hash,
        'state': d.state,
        'state_label': d.state_label,
        'paused': d.paused,
        'progress': d.progress,
        'total_size': d.total_size,
        'downloaded': d.downloaded,
        'uploaded': d.uploaded,
        'dl_rate': d.dl_rate,
        'ul_rate': d.ul_rate,
        'peers': d.peers,
        'seeds': d.seeds,
        'eta': d.eta,
        'error': d.error,
        'movie_url': reverse('movie_detail', kwargs={'pk': movies[f'{WEB_PREFIX}{d.info_hash}']})
                     if f'{WEB_PREFIX}{d.info_hash}' in movies else None,
    } for d in Download.objects.filter(remove='')]
    return JsonResponse({'alive': downloader_alive(), 'items': items})


@require_POST
def download_add(request):
    magnet = request.POST.get('magnet', '').strip()
    if not magnet.startswith('magnet:'):
        return JsonResponse({'error': 'ต้องเป็นลิงก์ magnet (ขึ้นต้นด้วย magnet:?)'}, status=400)
    try:
        d, created = add_download(magnet)
    except Exception as e:
        return JsonResponse({'error': f'magnet ไม่ถูกต้อง ({e})'}, status=400)
    return JsonResponse({'ok': True, 'created': created, 'alive': downloader_alive()})


@require_POST
def download_action(request, pk, action):
    d = get_object_or_404(Download, pk=pk)
    if action in ('pause', 'resume'):
        Download.objects.filter(pk=pk).update(paused=(action == 'pause'))
    elif action == 'remove':
        Download.objects.filter(pk=pk).update(remove='torrent')
    elif action == 'remove_data':
        path = d.content_path
        if not stop_and_forget(d):
            return JsonResponse({'error': 'ตัวโหลดยังไม่ปล่อยไฟล์ ลองอีกครั้ง'}, status=409)
        if path and os.path.exists(to_local(path)):
            try:
                send_to_trash(path)
            except TrashError as e:
                return JsonResponse({'error': str(e)}, status=409)
    else:
        raise Http404
    sync_downloads()
    return JsonResponse({'ok': True})
