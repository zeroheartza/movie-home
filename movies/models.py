from django.db import models


class Movie(models.Model):
    """หนังหนึ่งเรื่องในคลัง — มาจาก 3 แหล่ง (ดูจาก key):
    'lt:<info_hash>'   โหลดผ่านตัวโหลดในเว็บ
    'bt:<file>.torrent' อยู่ใน BitTorrent/uTorrent (เมื่อเปิด BT_SYNC)
    'dir:<path>'       เจอในโฟลเดอร์หนัง (MOVIE_DIRS)
    """
    POSTER_WEB = 'web'
    POSTER_VIDEO = 'video'
    POSTER_UPLOAD = 'upload'
    POSTER_SOURCES = [
        (POSTER_WEB, 'จาก TMDB'),
        (POSTER_VIDEO, 'ตัดจากวิดีโอ'),
        (POSTER_UPLOAD, 'อัปโหลดเอง'),
    ]

    key = models.CharField(max_length=1000, unique=True)
    name = models.CharField('ชื่อไฟล์/torrent', max_length=500)
    path = models.CharField('ที่อยู่ไฟล์', max_length=1000, blank=True)

    # ข้อมูลหนัง (เดาจากชื่อไฟล์ก่อน แล้วเติมจาก TMDB)
    title = models.CharField('ชื่อเรื่อง', max_length=500)
    original_title = models.CharField('ชื่อต้นฉบับ', max_length=500, blank=True)
    year = models.PositiveIntegerField('ปี', null=True, blank=True)
    overview = models.TextField('เรื่องย่อ', blank=True)
    genres = models.CharField('แนว', max_length=500, blank=True)  # คั่นด้วย |
    rating = models.FloatField('คะแนน (เต็ม 10)', null=True, blank=True)
    runtime = models.PositiveIntegerField('ความยาว (นาที)', null=True, blank=True)
    tmdb_id = models.PositiveIntegerField(null=True, blank=True)
    meta_tried = models.BooleanField(default=False)  # เคยค้น TMDB แล้ว

    poster = models.FileField('โปสเตอร์', upload_to='posters/', blank=True)
    poster_source = models.CharField(max_length=10, choices=POSTER_SOURCES, blank=True)
    poster_tried = models.BooleanField(default=False)  # เคยลองตัดเฟรมจากไฟล์ที่โหลดเสร็จแล้ว
    backdrop = models.FileField('ภาพพื้นหลัง', upload_to='backdrops/', blank=True)

    # สถานะไฟล์
    percent = models.FloatField('เปอร์เซ็นต์', null=True, blank=True)
    downloaded = models.BigIntegerField('ขนาด/โหลดแล้ว (ไบต์)', default=0)
    added_on = models.DateTimeField('เพิ่มเมื่อ', null=True, blank=True)
    completed_on = models.DateTimeField('เสร็จเมื่อ', null=True, blank=True)
    finished = models.BooleanField('พร้อมดู', default=False)
    in_client = models.BooleanField('ยังอยู่ในโปรแกรมโหลด', default=True)
    hidden = models.BooleanField('ซ่อน', default=False)
    files_missing = models.BooleanField('ไฟล์หาย', default=False)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-added_on']

    def __str__(self):
        return self.title

    @property
    def genre_list(self):
        return [g for g in self.genres.split('|') if g]

    @property
    def source(self):
        return self.key.split(':', 1)[0]

    @property
    def display_title(self):
        return f'{self.title} ({self.year})' if self.year else self.title


class Download(models.Model):
    """torrent ที่โหลดด้วยตัวโหลดในเว็บ (libtorrent) — เว็บเขียนคำสั่ง, ตัวโหลดเขียนสถานะกลับ"""
    STATE_QUEUED = 'queued'
    STATE_METADATA = 'metadata'
    STATE_CHECKING = 'checking'
    STATE_DOWNLOADING = 'downloading'
    STATE_SEEDING = 'seeding'
    STATE_FINISHED = 'finished'
    STATE_PAUSED = 'paused'
    STATE_ERROR = 'error'
    STATE_LABELS = {
        STATE_QUEUED: 'รอตัวโหลด', STATE_METADATA: 'กำลังหาข้อมูล torrent', STATE_CHECKING: 'กำลังตรวจไฟล์',
        STATE_DOWNLOADING: 'กำลังโหลด', STATE_SEEDING: 'กำลังแชร์ (seed)', STATE_FINISHED: 'เสร็จแล้ว',
        STATE_PAUSED: 'หยุดไว้', STATE_ERROR: 'ผิดพลาด',
    }

    info_hash = models.CharField(max_length=64, unique=True)
    magnet = models.TextField()
    code = models.CharField(max_length=50, blank=True)  # ไม่ได้ใช้แล้ว (เก็บไว้ให้ตัวโหลดเดิมใช้ได้)
    name = models.CharField(max_length=500, blank=True)
    save_path = models.CharField(max_length=1000)
    files = models.TextField(blank=True)  # path ของไฟล์ใน torrent คั่นด้วย \n (ได้หลังได้ metadata)

    # คำสั่งจากเว็บ
    paused = models.BooleanField(default=False)
    remove = models.CharField(max_length=10, blank=True)  # '' / 'torrent' / 'data'

    # สถานะจากตัวโหลด
    state = models.CharField(max_length=20, default=STATE_QUEUED)
    progress = models.FloatField(default=0)  # 0-100
    total_size = models.BigIntegerField(default=0)
    downloaded = models.BigIntegerField(default=0)
    uploaded = models.BigIntegerField(default=0)
    dl_rate = models.IntegerField(default=0)
    ul_rate = models.IntegerField(default=0)
    peers = models.IntegerField(default=0)
    seeds = models.IntegerField(default=0)
    error = models.TextField(blank=True)
    added_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-added_at']

    def __str__(self):
        return self.name or self.info_hash

    @property
    def state_label(self):
        return self.STATE_LABELS.get(self.state, self.state)

    @property
    def eta(self):
        """วินาทีที่เหลือ (None ถ้าไม่รู้)"""
        left = self.total_size - self.downloaded
        return int(left / self.dl_rate) if self.dl_rate > 0 and left > 0 else None

    @property
    def content_path(self):
        """path ของตัวหนัง (torrent ไฟล์เดียว = ตัวไฟล์ / หลายไฟล์ = โฟลเดอร์ชื่อ torrent)
        ใช้ตัวคั่นตามรูปแบบของ save_path ไม่ใช่ของเครื่องที่รัน"""
        if not self.name:
            return ''
        sep = '\\' if ('\\' in self.save_path or ':' in self.save_path) else '/'
        return self.save_path.rstrip('\\/') + sep + self.name

    @property
    def file_list(self):
        return [f for f in self.files.split('\n') if f]
