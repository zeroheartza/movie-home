from .downloads import downloader_alive
from .models import Download


def downloads(request):
    """จำนวนที่กำลังโหลดอยู่ ไว้โชว์ป้ายบนเมนู"""
    return {
        'nav_downloading': Download.objects.filter(remove='', finished_at__isnull=True).count(),
        'nav_downloader_alive': downloader_alive(),
    }
